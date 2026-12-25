/**
 * Content packs — pieces shared between a campaign's own screen
 * (`CampaignSettingsPacks.jsx`, CAMP-15, lane 3) and the instance's
 * (`pages/admin/AdminPacks.jsx`, ADMIN-11, lane 9 page 4d).
 *
 * Lane 3 built the list, a pack's row, turning one off (already admin-gated
 * regardless of scope — `CA-110`, disabling is the answer to a rightsholder's
 * notice, and the host is who answers it) and the load form fresh in the kit,
 * with a header noting "when lane 9 rebuilds Admin it can take this one". This
 * module is that taking: extracted rather than copied, so the affirmation's
 * exact words, the re-arm-on-a-422 behaviour and the unchecked-after-every-
 * import rule can never drift between the two screens that both depend on
 * getting them right.
 *
 * What differs by scope is a handful of props, never behaviour: `campaignId`
 * (null at instance scope, which is also what `runImport` and every
 * `api/contentPacks.js` action route dispatch on), and the words a "who can
 * look things up in it" choice is offered in — a campaign's two members ("GM
 * only"/"Everyone here") against an instance pack's every campaign that loads
 * it ("Only GMs"/"Every member", AD-120), whose default is the other way
 * round: a campaign starts a fresh pack at GM only, but an instance pack
 * starts at every member, matching what the server falls back to when a
 * request omits `default_visibility` (`content_packs.py`'s instance import).
 */

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Check,
  Chip,
  Field,
  Fold,
  Form,
  FormActions,
  FormTwo,
  Icon,
  InlineError,
  Modal,
  Segmented,
  Select,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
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
} from "../api/contentPacks.js";
import { formatZoned } from "../utils/datetime.js";
import { plainError } from "../utils/plainError.js";
import { SheetReport, warningsBesideReport } from "./packSheets.jsx";
import "./contentPacksShared.css";

/** How often a pack that is still loading is read again (#553 §10). */
export const POLL_INTERVAL_MS = 3000;

/** Each state in words and a mark, never the colour alone (`IS-295`). */
export const STATUS = {
  active: { label: "In use", kind: "on" },
  importing: { label: "Loading", kind: "warn" },
  failed: { label: "Would not load", kind: "live" },
  disabled: { label: "Turned off", kind: "default" },
};

export const plural = (n, word) => {
  // "ancestry" is "ancestries", not "ancestrys" (#1302); "day" stays "days".
  const many = /(s|x|ch|sh)$/.test(word)
    ? `${word}es`
    : /[^aeiou]y$/.test(word)
      ? `${word.slice(0, -1)}ies`
      : `${word}s`;
  return `${n} ${n === 1 ? word : many}`;
};

/**
 * "v1.2" for a bare number, and the version as given otherwise: a pack built
 * from "pf2e-8.6.1" or "v2026-10-17" already says what it is, and "vpf2e-8.6.1"
 * read as a typo (#1302).
 */
export const versionLabel = (version) => (/^\d/.test(String(version)) ? `v${version}` : String(version));

/** "214 creatures, 40 hazards" — or the record count, when that is all there is. */
export function whatsInIt(counts) {
  const kinds = Object.entries(counts?.by_kind ?? {}).filter(([, n]) => n > 0);
  if (kinds.length) return kinds.map(([kind, n]) => plural(n, kind)).join(", ");
  if (typeof counts?.records === "number") return plural(counts.records, "record");
  return null;
}

/** D371: which D&D rules a 5e pack's content is from, as the row says it. */
export const EDITION_LABELS = {
  2024: "2024 rules",
  2014: "2014 rules",
  mixed: "2014 and 2024 rules mixed",
};

/**
 * D371: a 5e pack whose rules aren't the campaign's is labelled, never
 * blocked: the GM may want it anyway. Null when they match, or either is
 * unknown.
 */
export function editionMismatch(packEdition, rules) {
  if (!packEdition || !rules || packEdition === rules) return null;
  const theirs = EDITION_LABELS[packEdition] ?? packEdition;
  return `Not this campaign’s rules: it has the ${theirs}, and this campaign uses the ${EDITION_LABELS[rules]}.`;
}

export const onDay = (iso) => (iso ? formatZoned(iso, null, { day: "numeric", month: "long" }) : "");

/**
 * Why an import did not happen, in words a person can act on.
 *
 * A 4xx carries the server's own sentence about the file or the address —
 * "that address answered with a web page", "that file is empty" — which is the
 * only thing that says what to change, so it is shown. Anything else (a 500, a
 * dropped connection) is never shown as it came (`CA-003`): it says what
 * happened and that nothing changed.
 */
export function importFailure(err) {
  // The server's 413 says the limit in bytes; this says it in megabytes.
  if (err?.status === 413) return "Not loaded: that file is over 50 MB. Nothing was added.";
  const said = plainError(err, null);
  return said
    ? `Not loaded: ${said.replace(/\.?\s*$/, ".")} Nothing was added.`
    : "Not loaded — the server did not answer. Nothing was added; try again.";
}

/** Import an instance pack, or one campaign's own — the same dispatch on
 *  `campaignId` every other `api/contentPacks.js` action route already makes
 *  (`packBase`). */
const runImport = (campaignId, params) =>
  campaignId ? importCampaignPack(campaignId, params) : importInstancePack(params);

/* ── One pack ─────────────────────────────────────────────────────────────── */

/** `ofRecords`: the licences the pack's records carry themselves (#1741). */
export function Licence({ licence, ofRecords = [] }) {
  const name = licence?.name || licence?.id;
  if (!name && ofRecords.length) {
    return (
      <div className="pk__lic">
        <Icon name="good" /> <b>No license for the whole pack</b>. Its entries carry their own:{" "}
        {[...new Set(ofRecords.map((l) => l.name || l.id).filter(Boolean))].join(", ") || "see the notices"}.
        <Fold summary="The notices they carry">
          {ofRecords.map((l) => (
            <p key={`${l.id}|${l.name}|${l.notice}`} className="pk__notice">
              {l.notice || l.name}
            </p>
          ))}
        </Fold>
      </div>
    );
  }
  if (!name) {
    return (
      <div className="pk__lic">
        <Icon name="warning" /> <b>No license given</b>. Nothing in this pack can be exported.
      </div>
    );
  }
  return (
    <div className="pk__lic">
      <Icon name="good" /> <b>{name}</b>
      {licence.url && (
        <>
          {" · "}
          <a className="textlink" href={licence.url} target="_blank" rel="noreferrer noopener">
            terms
          </a>
        </>
      )}
      {licence.notice && (
        <Fold summary="The notice it carries">
          <p className="pk__notice">{licence.notice}</p>
        </Fold>
      )}
    </div>
  );
}

export function PackRow({ pack, campaignId, admin, systemName, importer, turningOn, error, onRemove, onTurnOff, onTurnOn, turningOff, rules = null, children }) {
  const status = STATUS[pack.status] ?? { label: pack.status, kind: "default" };
  const settled = pack.status === "active" || pack.status === "disabled";
  const licensed = Boolean(pack.licence?.name || pack.licence?.id || pack.record_licences?.length);
  // An administrator turned it off, so only one may export or remove it.
  const blocked = pack.status === "disabled" && !admin;
  const update = settled ? pack.pending_update : null;
  const newer = update?.version ? versionLabel(update.version) : "a newer version";
  const what = whatsInIt(pack.counts);
  const system = systemName(pack.system_key) ?? "Unknown system";
  const edition = pack.edition ? EDITION_LABELS[pack.edition] : null;
  const mismatch = editionMismatch(pack.edition, rules);

  return (
    <li className={`pk${pack.status === "disabled" ? " pk--off" : ""}`} data-testid="pack-row">
      <div className="pk__main">
        <div className="pk__top">
          <span className="pk__name">{pack.name}</span>
          {pack.version && <span className="faint">{versionLabel(pack.version)}</span>}
          <Chip kind={status.kind}>{status.label}</Chip>
        </div>
        <div className="pk__meta">
          {system}
          {edition && ` · ${edition}`}
          {pack.status === "importing" ? " · reading the file" : what ? ` · ${what}` : ""}
          {pack.status === "failed" && " · nothing imported"}
        </div>
        {pack.status === "importing" && (
          <Busy since={pack.imported_at ? Date.parse(pack.imported_at) : null}>
            You can leave this page; it carries on.
          </Busy>
        )}
        {pack.status_detail && pack.status === "failed" && (
          <div className="pk__detail pk__detail--bad">
            <Icon name="warning" /> {pack.status_detail}
          </div>
        )}
        {update?.state === "reading" && (
          <Busy since={update.at ? Date.parse(update.at) : null}>
            Loading {newer}. What was loaded before stays as it is until that’s done.
          </Busy>
        )}
        {update?.state === "failed" && (
          <div className="pk__detail pk__detail--bad">
            <Icon name="warning" /> {newer[0].toUpperCase() + newer.slice(1)} didn’t load, so this is still the version
            from before.{update.detail ? ` ${update.detail}` : ""}
          </div>
        )}
        {mismatch && <div className="pk__detail">{mismatch}</div>}
        {pack.status_detail && pack.status === "disabled" && (
          <div className="pk__detail">Turned off by an administrator: “{pack.status_detail}”</div>
        )}
        {pack.status !== "importing" && pack.status !== "failed" && (
          <Licence licence={pack.licence} ofRecords={pack.record_licences} />
        )}
        <div className="pk__by">
          {importer ? `Loaded by ${importer}, ` : "Loaded "}
          {onDay(pack.imported_at)}
        </div>
        {/* SH-034: the failure beside the thing that failed. */}
        {error && <InlineError>{error}</InlineError>}
      </div>
      <div className="pk__acts">
        {admin && settled && pack.status === "disabled" && (
          <Button variant="ghost" size="sm" busy={turningOn} onClick={onTurnOn}>
            Turn on
          </Button>
        )}
        {admin && settled && pack.status !== "disabled" && (
          <Button variant="ghost" size="sm" onClick={onTurnOff} aria-expanded={turningOff}>
            Turn off
          </Button>
        )}
        {admin && !campaignId && settled && (
          <Link className="btn btn--ghost btn--sm" to={`/admin/packs/${pack.id}/browse`}>
            Browse
          </Link>
        )}
        {settled && licensed && !blocked && (
          // A link, not a fetch: the zip's filename comes with it, and a pack
          // can be 50 MB.
          <a className="btn btn--ghost btn--sm" href={exportPackUrl(pack.id, { campaignId })} download>
            Export
          </a>
        )}
        {!blocked && (
          <Button variant="ghost" size="sm" onClick={onRemove}>
            {pack.status === "importing" ? "Stop" : "Remove"}
          </Button>
        )}
      </div>
      {children}
    </li>
  );
}

/** `CA-111`: an administrator's reason is required, and it is what the GM reads afterwards. */
export function TurnOffForm({ pack, onDone, onCancel }) {
  const [reason, setReason] = useState("");
  const turn = useAsync(async () => {
    await disablePack(pack.id, reason.trim());
    onDone();
  });
  return (
    <Form className="pk__form" onSubmit={() => reason.trim() && turn.run()}>
      <Field
        label="Why it is being turned off"
        required
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        hint={
          <>
            <Icon name="lock" /> Recorded in the audit log, and shown on the pack to the campaign’s GM.
          </>
        }
      />
      {turn.failed && <InlineError onRetry={turn.retry}>It was not turned off. {plainError(turn.error, "Nothing changed.")}</InlineError>}
      <FormActions>
        <Button type="submit" variant="danger" busy={turn.busy} why={reason.trim() ? undefined : "Say why first."}>
          Turn it off
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/* ── The list ─────────────────────────────────────────────────────────────── */

/** `extra(pack)` renders under a row: Admin's sheet definitions of that pack (IS-430). */
export function Loaded({ campaignId, admin, systemName, names, list, reload, extra, rules = null }) {
  const [fresh, setFresh] = useState({});
  const [removing, setRemoving] = useState(null);
  const [turningOff, setTurningOff] = useState(null);
  const [onId, setOnId] = useState(null);
  const [rowError, setRowError] = useState(null); // { id, text }

  // The rows stay on screen while the list is read again after a change, so a
  // removal does not blank the section for a moment. Kept from the last answer
  // in state rather than a ref, which render may not read.
  const [last, setLast] = useState(null);
  if (list.status === "done" && list.result !== last) setLast(list.result);
  const rows = list.status === "done" ? list.result : last;

  // D371: for a 5e campaign, the packs of its own rules come first; the
  // order is otherwise the server's (by name), and nothing is hidden.
  const packs = useMemo(() => {
    const all = (rows ?? []).map((p) => fresh[p.id] ?? p);
    if (!rules) return all;
    const rank = (p) => (p.system_key === "dnd5e" && p.edition && p.edition !== rules ? 1 : 0);
    return all.map((p, i) => [p, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([p]) => p);
  }, [rows, fresh, rules]);

  // A pack over 2 MiB is read by a worker and comes back "importing"; it is
  // read again until it settles. Keyed on *which* packs are loading, so the
  // timer is not rebuilt on every answer.
  const loadingKey = packs
    .filter((p) => p.status === "importing" || p.pending_update?.state === "reading")
    .map((p) => p.id)
    .join(",");
  useEffect(() => {
    if (!loadingKey) return undefined;
    const ids = loadingKey.split(",");
    const timer = setInterval(() => {
      ids.forEach((packId) =>
        getPack(packId, { campaignId })
          .then((next) => setFresh((f) => ({ ...f, [next.id]: next })))
          // A missed read is not worth a banner: the next is three seconds off.
          .catch(() => {}),
      );
    }, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [loadingKey, campaignId]);

  const again = () => {
    setFresh({});
    reload();
  };

  const remove = useAsync(async (pack) => {
    await deletePack(pack.id, { campaignId });
    setRemoving(null);
    again();
  });
  const turnOn = useAsync(async (pack) => {
    setOnId(pack.id);
    try {
      await enablePack(pack.id);
      again();
    } catch (e) {
      setRowError({ id: pack.id, text: `It was not turned back on. ${plainError(e, "Nothing changed; try again.")}` });
    } finally {
      setOnId(null);
    }
  });

  if (list.failed && !rows) {
    return (
      <Banner
        kind="warn"
        title="The packs would not load"
        actions={
          <Button size="sm" onClick={reload}>
            Try again
          </Button>
        }
      >
        Nothing has changed: everything loaded is still in use at the table.
      </Banner>
    );
  }
  if (!rows) return <Busy>Loading the packs…</Busy>;
  if (packs.length === 0) {
    return (
      <p className="muted qb-set__lead">
        Nothing loaded yet. A pack is a file of rules, monsters or items that the wiki and the table can then look
        things up in.
      </p>
    );
  }

  const records = removing?.counts?.records ?? 0;
  return (
    <>
      <ul className="pks">
        {packs.map((pack) => (
          <PackRow
            key={pack.id}
            pack={pack}
            campaignId={campaignId}
            admin={admin}
            systemName={systemName}
            rules={pack.system_key === "dnd5e" ? rules : null}
            importer={pack.imported_by ? names[pack.imported_by] : null}
            turningOn={onId === pack.id}
            turningOff={turningOff === pack.id}
            error={rowError?.id === pack.id ? rowError.text : null}
            onRemove={() => {
              remove.reset();
              setRemoving(pack);
            }}
            onTurnOn={() => {
              setRowError(null);
              turnOn.run(pack);
            }}
            onTurnOff={() => setTurningOff(turningOff === pack.id ? null : pack.id)}
          >
            {extra?.(pack)}
            {turningOff === pack.id && (
              <TurnOffForm
                pack={pack}
                onCancel={() => setTurningOff(null)}
                onDone={() => {
                  setTurningOff(null);
                  again();
                }}
              />
            )}
          </PackRow>
        ))}
      </ul>
      {list.failed && (
        <InlineError onRetry={reload}>The list could not be read again. What is shown may be out of date.</InlineError>
      )}
      {!admin && (
        <p className="form__hint pk__after">Turning a pack off, rather than removing it, is an administrator’s job.</p>
      )}

      {/* D12's middle tier: say how much goes, then do it. */}
      <Modal
        open={Boolean(removing)}
        onClose={() => !remove.busy && setRemoving(null)}
        tier="confirm"
        title={removing?.status === "importing" ? `Stop loading ${removing?.name}?` : `Remove ${removing?.name}?`}
        confirmLabel={removing?.status === "importing" ? "Stop it" : "Remove the pack"}
        confirmVariant="danger"
        busy={remove.busy}
        onConfirm={() => remove.run(removing)}
      >
        <p>
          {removing?.status === "importing"
            ? "It comes out of the list, with anything it has read so far."
            : `Its ${plural(records, "record")} go from ${campaignId ? "this" : "every"} campaign’s look-ups and from the table. This cannot be undone.`}
        </p>
        {remove.failed && <InlineError>It was not removed. {plainError(remove.error, "Nothing changed; try again.")}</InlineError>}
      </Modal>
    </>
  );
}

/* ── Loading one (`AD-147`, `CA-112`–`CA-120`) ────────────────────────────── */

const SOURCES = [
  { value: "file", label: "A file" },
  { value: "url", label: "A web address" },
];

/** What came of loading a pack, once the server has answered. `ready` is said
 *  of one that can be looked things up in now. A pack an administrator turned
 *  off stays off whatever is loaded into it (#1739), so it isn't "in". */
export function LoadedBanner({ outcome: { name, mode, pack }, ready }) {
  if (mode === "queued")
    return (
      <Banner kind="quiet" icon="clock" title={`${name} is loading in the background`}>
        It takes a few minutes. It shows in the list above as it goes, and you can leave this page.
        {pack?.pending_update ? " The version loaded before stays as it is until then." : ""}
      </Banner>
    );
  if (pack?.status === "disabled")
    return (
      <Banner kind="quiet" title={`${name} is loaded, and still turned off`}>
        Turn it on in the list above to look things up in it.
      </Banner>
    );
  return (
    <Banner kind="quiet" title={`${name} is in`}>
      {ready}
    </Banner>
  );
}

/** A campaign's own two members (CA-117, replaced). */
export const CAMPAIGN_WHO = [
  { value: "gm", label: "GMs only" },
  { value: "members", label: "Everyone here" },
];

/** An instance pack's every campaign that loads it (AD-120, replaced). */
export const INSTANCE_WHO = [
  { value: "gm", label: "Only GMs" },
  { value: "members", label: "Every member" },
];

export function LoadOne({ campaignId = null, systems, onLoaded, whoOptions = CAMPAIGN_WHO, defaultWho = "gm" }) {
  const [source, setSource] = useState("file");
  const [file, setFile] = useState(null);
  const [fileKey, setFileKey] = useState(0);
  const [url, setUrl] = useState("");
  const [systemKey, setSystemKey] = useState("");
  const [format, setFormat] = useState("");
  const [who, setWho] = useState(defaultWho);
  const [affirmed, setAffirmed] = useState(false);
  // The wording the server sent back with a 422, which replaces the first.
  const [reworded, setReworded] = useState(null);
  const [said, setSaid] = useState(null); // an error sentence
  const [outcome, setOutcome] = useState(null);

  const first = useAsync(fetchAffirmation, { immediate: true });
  const formats = useAsync(fetchFormats, { immediate: true });
  const affirmation = reworded ?? (first.status === "done" ? first.result : null);
  const formatList = formats.status === "done" ? (formats.result ?? []) : [];

  const hasSource = source === "file" ? Boolean(file) : url.trim().length > 0;

  const load = useAsync(async () => {
    setSaid(null);
    setOutcome(null);
    try {
      const result = await runImport(campaignId, {
        file: source === "file" ? file : null,
        url: source === "url" ? url.trim() : null,
        systemKey,
        format,
        defaultVisibility: who,
        affirmed: true,
        affirmationVersion: affirmation.version,
      });
      setOutcome({
        name: result.pack?.name ?? "The pack",
        pack: result.pack,
        mode: result.mode,
        warnings: result.warnings ?? [],
        // IS-430: the validator's report on each sheet definition it carried.
        sheets: result.sheet_definitions ?? [],
      });
      // Affirming is per import: the next pack is a different claim about a
      // different file.
      setAffirmed(false);
      setFile(null);
      setFileKey((k) => k + 1);
      setUrl("");
      setReworded((r) => (r ? { ...r, changed: false } : r));
      onLoaded();
    } catch (err) {
      const fresh = affirmationFromError(err);
      if (fresh) {
        // `CA-118`: re-arm with the new words rather than ask for a reload.
        setReworded({ version: fresh.version, text: fresh.text, changed: true });
        setAffirmed(false);
      } else {
        setSaid(importFailure(err));
      }
    }
  });

  // D22: a chosen file or a typed address is something to lose. Both scopes'
  // sections share this name (`settingsSection("packs").label`, `adminSections.js`'s
  // "Content packs"), so there is nothing to pass in that would ever differ.
  useLeaveGuard(hasSource && !load.busy, "Content packs");

  const why = !affirmation
    ? "The affirmation has not loaded yet."
    : !hasSource
      ? source === "file"
        ? "Choose a file first."
        : "Give the address first."
      : !affirmed
        ? "Tick the affirmation first."
        : undefined;

  const formatNames = formatList.map((f) => f.name).filter(Boolean);

  return (
    <Form onSubmit={() => !why && load.run()}>
      <div className="form__row">
        <span className="form__lab">From</span>
        <Segmented label="From" options={SOURCES} value={source} onChange={setSource} />
      </div>

      {source === "file" ? (
        <Field
          key={`file-${fileKey}`}
          label="The file"
          type="file"
          onChange={(e) => {
            setFile(e.target.files?.[0] ?? null);
            setSaid(null);
          }}
          hint={`${formatNames.length ? `${formatNames.join(", ")}. ` : ""}Up to 50 MB.`}
        />
      ) : (
        <Field
          label="The address"
          type="url"
          placeholder="https://packs.example/bestiary.zip"
          value={url}
          onChange={(e) => {
            setUrl(e.target.value);
            setSaid(null);
          }}
          hint="Wayside Table can download a JSON or Zip file from a URL, up to 50 MB. The URL must be reachable from the server, not just from your computer."
        />
      )}

      <FormTwo>
        {/* Not just "Game system": on a settings page that would read as the
            campaign's own system, which General sets and this is not. */}
        <Select label="Game system for this pack" value={systemKey} onChange={(e) => setSystemKey(e.target.value)}>
          <option value="">From the pack</option>
          {systems.map((s) => (
            <option key={s.id} value={s.key}>
              {s.short_name || s.name}
            </option>
          ))}
        </Select>
        <Select label="Format" value={format} onChange={(e) => setFormat(e.target.value)}>
          <option value="">Work it out</option>
          {formatList.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </Select>
      </FormTwo>

      {/* `CA-117`, replaced: the code offered Default (GM only), Everyone and
          GM only — but at campaign scope the default *is* GM only, so the
          third was a second name for one of the other two. */}
      <div className="form__row">
        <span className="form__lab">Who can look things up in it</span>
        <Segmented label="Who can look things up in it" options={whoOptions} value={who} onChange={setWho} />
      </div>

      {/* `CA-118`: the words are the server's, never this file's, so there is
          a moment with none. */}
      <div className="affirm">
        {first.failed && !reworded ? (
          <InlineError onRetry={first.retry}>
            The affirmation would not load, so nothing can be loaded yet.
          </InlineError>
        ) : !affirmation ? (
          <Busy>Loading the affirmation…</Busy>
        ) : (
          <>
            {reworded?.changed && (
              <p className="form__err">
                <Icon name="warning" /> The wording changed while this page was open. Read it again and tick it again
                — nothing was loaded.
              </p>
            )}
            <Check
              label="I have the right to load this"
              hint={
                <>
                  <span data-testid="affirmation-text">{affirmation.text}</span>{" "}
                  <span className="faint">(version {affirmation.version})</span>
                </>
              }
              checked={affirmed}
              disabled={load.busy}
              onChange={setAffirmed}
            />
          </>
        )}
      </div>

      {said && <InlineError>{said}</InlineError>}

      <FormActions>
        <Button type="submit" variant="primary" busy={load.busy} why={load.busy ? undefined : why}>
          {load.busy ? "Importing…" : "Load the pack"}
        </Button>
      </FormActions>

      {outcome && (
        <div className="qb-set__outcome">
          <LoadedBanner
            outcome={outcome}
            ready={
              whatsInIt(outcome.pack?.counts)
                ? `${whatsInIt(outcome.pack?.counts)}, ready to look up here and at the table.`
                : "Ready to look up here and at the table."
            }
          />
          {warningsBesideReport(outcome.warnings, outcome.sheets).length > 0 && (
            <ul className="warns">
              {warningsBesideReport(outcome.warnings, outcome.sheets).map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
          <SheetReport entries={outcome.sheets} />
        </div>
      )}
    </Form>
  );
}
