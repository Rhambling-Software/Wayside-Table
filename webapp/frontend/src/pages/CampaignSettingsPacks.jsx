/**
 * Settings → Content packs (CAMP-15): the rules and bestiary content loaded
 * for this campaign alone, and the form that loads one.
 *
 * **Built fresh, not on top of `components/ContentPacks.jsx`.** That component
 * still serves Admin → Content packs (ADMIN-11, lane 9) in the old look, with
 * the instance's starter packs and its own tests. Giving it a design-system
 * skin here would change Admin mid-lane; leaving it alone and building this
 * section in the kit keeps both honest. What the two share is the API module
 * (`api/contentPacks.js`) and the rules that make this screen careful — the
 * affirmation's words are the server's, it re-arms on a 422 instead of asking
 * for a reload, and it is unticked after every import — so neither can drift
 * on the part that matters. When lane 9 rebuilds Admin it can take this one.
 *
 * **What a GM can do, and what is an administrator's.** Load, export and
 * remove are any GM's (`require_gm`). Turning a pack off and on is the answer
 * to a rightsholder's notice, so it is an administrator's even here (`CA-110`);
 * a GM who is not one sees no such control at all, rather than a greyed one.
 *
 * **What a pack's row offers depends on its state.** A pack still loading can
 * only be stopped, and one that would not load can only be removed: turning
 * off a pack that never loaded means nothing, and exporting one that is half
 * read is exporting nothing. A pack with no licence has no Export either — its
 * licence line already says why (`IS-188`).
 *
 * **Not built: giving a pack a licence (`IS-315`).** No endpoint sets one, so
 * the drawing's "Say what its licence is" would be a control that does nothing
 * (D36). The row still says plainly that nothing in the pack can be exported.
 */

import { useEffect, useMemo, useState } from "react";
import { useParams } from "react-router";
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
  Section,
  SectionBoundary,
  Segmented,
  Select,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { useAuth } from "../hooks/useAuth.jsx";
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
  listPacks,
} from "../api/contentPacks.js";
import { fetchMembers } from "../api/campaigns.js";
import { fetchGameSystems } from "../api/gameSystems.js";
import { formatZoned } from "../utils/datetime.js";
import { plainError } from "../utils/plainError.js";

const SECTION = settingsSection("packs");
const LEAD = "Rules and bestiary content for this campaign alone. Only its GMs can look things up in it, unless you say otherwise.";

/** How often a pack that is still loading is read again (#553 §10). */
export const POLL_INTERVAL_MS = 3000;

/** Each state in words and a mark, never the colour alone (`IS-295`). */
const STATUS = {
  active: { label: "In use", kind: "on" },
  importing: { label: "Loading", kind: "warn" },
  failed: { label: "Would not load", kind: "live" },
  disabled: { label: "Turned off", kind: "default" },
};

const plural = (n, word) => {
  const many = /(s|x|ch|sh)$/.test(word) ? `${word}es` : `${word}s`;
  return `${n} ${n === 1 ? word : many}`;
};

/** "214 creatures, 40 hazards" — or the record count, when that is all there is. */
function whatsInIt(counts) {
  const kinds = Object.entries(counts?.by_kind ?? {}).filter(([, n]) => n > 0);
  if (kinds.length) return kinds.map(([kind, n]) => plural(n, kind)).join(", ");
  if (typeof counts?.records === "number") return plural(counts.records, "record");
  return null;
}

const onDay = (iso) => (iso ? formatZoned(iso, null, { day: "numeric", month: "long" }) : "");

/**
 * Why an import did not happen, in words a person can act on.
 *
 * A 4xx carries the server's own sentence about the file or the address —
 * "that address answered with a web page", "that file is empty" — which is the
 * only thing that says what to change, so it is shown. Anything else (a 500, a
 * dropped connection) is never shown as it came (`CA-003`): it says what
 * happened and that nothing changed.
 */
function importFailure(err) {
  // The server's 413 says the limit in bytes; this says it in megabytes.
  if (err?.status === 413) return "Not loaded: that file is over 50 MB. Nothing was added.";
  const said = plainError(err, null);
  return said
    ? `Not loaded: ${said.replace(/\.?\s*$/, ".")} Nothing was added.`
    : "Not loaded — the server did not answer. Nothing was added; try again.";
}

/* ── One pack ─────────────────────────────────────────────────────────────── */

function Licence({ licence }) {
  const name = licence?.name || licence?.id;
  if (!name) {
    return (
      <div className="pk__lic">
        <Icon name="warning" /> <b>No licence given</b> — nothing in this pack can be exported.
      </div>
    );
  }
  return (
    <div className="pk__lic">
      <Icon name="good" /> <b>{name}</b>
      {licence.url && (
        <>
          {" · "}
          <a href={licence.url} target="_blank" rel="noreferrer noopener">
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

function PackRow({ pack, campaignId, admin, systemName, importer, turningOn, error, onRemove, onTurnOff, onTurnOn, turningOff, children }) {
  const status = STATUS[pack.status] ?? { label: pack.status, kind: "default" };
  const settled = pack.status === "active" || pack.status === "disabled";
  const licensed = Boolean(pack.licence?.name || pack.licence?.id);
  const what = whatsInIt(pack.counts);
  const system = systemName(pack.system_key) ?? "Unknown system";

  return (
    <li className={`pk${pack.status === "disabled" ? " pk--off" : ""}`} data-testid="pack-row">
      <div className="pk__main">
        <div className="pk__top">
          <span className="pk__name">{pack.name}</span>
          {pack.version && <span className="faint">v{pack.version}</span>}
          <Chip kind={status.kind}>{status.label}</Chip>
        </div>
        <div className="pk__meta">
          {system}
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
        {pack.status_detail && pack.status === "disabled" && (
          <div className="pk__detail">Turned off by an administrator: “{pack.status_detail}”</div>
        )}
        {pack.status !== "importing" && pack.status !== "failed" && <Licence licence={pack.licence} />}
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
        {settled && licensed && (
          // A link, not a fetch: the zip's filename comes with it, and a pack
          // can be 50 MB (the reason `ContentPacks.jsx` gives, too).
          <a className="btn btn--ghost btn--sm" href={exportPackUrl(pack.id, { campaignId })} download>
            Export
          </a>
        )}
        <Button variant="ghost" size="sm" onClick={onRemove}>
          {pack.status === "importing" ? "Stop" : "Remove"}
        </Button>
      </div>
      {children}
    </li>
  );
}

/** `CA-111`: an administrator's reason is required, and it is what the GM reads afterwards. */
function TurnOffForm({ pack, onDone, onCancel }) {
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
      {turn.failed && <InlineError onRetry={turn.retry}>It was not turned off. Nothing changed.</InlineError>}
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

function Loaded({ campaignId, admin, systemName, names, list, reload }) {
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

  const packs = useMemo(() => (rows ?? []).map((p) => fresh[p.id] ?? p), [rows, fresh]);

  // A pack over 2 MiB is read by a worker and comes back "importing"; it is
  // read again until it settles. Keyed on *which* packs are loading, so the
  // timer is not rebuilt on every answer.
  const loadingKey = packs
    .filter((p) => p.status === "importing")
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
    } catch {
      setRowError({ id: pack.id, text: "It was not turned back on. Nothing changed; try again." });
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
        <p className="form__hint qb-set__after">Turning a pack off, rather than removing it, is an administrator’s job.</p>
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
            : `Its ${plural(records, "record")} go from this campaign’s look-ups and from the table. This cannot be undone.`}
        </p>
        {remove.failed && <InlineError>It was not removed. Nothing changed; try again.</InlineError>}
      </Modal>
    </>
  );
}

/* ── Loading one (`AD-147`, `CA-112`–`CA-120`) ────────────────────────────── */

const SOURCES = [
  { value: "file", label: "A file" },
  { value: "url", label: "A web address" },
];
const WHO = [
  { value: "gm", label: "GM only" },
  { value: "members", label: "Everyone here" },
];

function LoadOne({ campaignId, systems, onLoaded }) {
  const [source, setSource] = useState("file");
  const [file, setFile] = useState(null);
  const [fileKey, setFileKey] = useState(0);
  const [url, setUrl] = useState("");
  const [systemKey, setSystemKey] = useState("");
  const [format, setFormat] = useState("");
  const [who, setWho] = useState("gm");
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
      const result = await importCampaignPack(campaignId, {
        file: source === "file" ? file : null,
        url: source === "url" ? url.trim() : null,
        systemKey,
        format,
        defaultVisibility: who,
        affirmed: true,
        affirmationVersion: affirmation.version,
      });
      setOutcome({ name: result.pack?.name ?? "The pack", pack: result.pack, mode: result.mode, warnings: result.warnings ?? [] });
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

  // D22: a chosen file or a typed address is something to lose.
  useLeaveGuard(hasSource && !load.busy, SECTION.label);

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
          hint="Quest Board fetches it itself, over http or https: a JSON file or a zip, up to 50 MB. It has to be reachable from the server, which is not always the same as from your desk."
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
        <Segmented label="Who can look things up in it" options={WHO} value={who} onChange={setWho} />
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
          {outcome.mode === "queued" ? (
            <Banner kind="quiet" icon="clock" title={`${outcome.name} is loading in the background`}>
              It is big enough to take a few minutes. It shows in the list above as it goes, and you can leave this
              page.
            </Banner>
          ) : (
            <Banner kind="quiet" title={`${outcome.name} is in`}>
              {whatsInIt(outcome.pack?.counts)
                ? `${whatsInIt(outcome.pack?.counts)}, ready to look up here and at the table.`
                : "Ready to look up here and at the table."}
            </Banner>
          )}
          {outcome.warnings.length > 0 && (
            <ul className="warns">
              {outcome.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Form>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

function Packs({ campaignId }) {
  const { user } = useAuth();
  const admin = Boolean(user?.is_admin);

  const list = useAsync(() => listPacks({ scope: "campaign", campaignId }), { immediate: true });
  const systems = useAsync(fetchGameSystems, { immediate: true });
  const members = useAsync(() => fetchMembers(campaignId), { immediate: true });

  const systemList = systems.status === "done" ? (systems.result ?? []) : [];
  const systemName = (key) => {
    if (!key) return null;
    const s = systemList.find((x) => x.key === key);
    return s ? s.short_name || s.name : key;
  };
  // Who loaded a pack, by name. The member list is the page's to ask for; if
  // it does not come, a row just says when.
  const names = Object.fromEntries(
    (members.status === "done" ? (members.result ?? []) : []).map((m) => [m.user_id, m.display_name]),
  );

  return (
    <>
      <SectionBoundary name="Loaded here">
        <Section
          first
          title={
            <>
              <Icon name="rules" /> Loaded here
            </>
          }
        >
          <Loaded
            campaignId={campaignId}
            admin={admin}
            systemName={systemName}
            names={names}
            list={list}
            reload={list.retry}
          />
        </Section>
      </SectionBoundary>
      <SectionBoundary name="Load one">
        <Section
          title={
            <>
              <Icon name="add" /> Load one
            </>
          }
        >
          <LoadOne campaignId={campaignId} systems={systemList} onLoaded={list.retry} />
        </Section>
      </SectionBoundary>
    </>
  );
}

export default function CampaignSettingsPacks() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);
  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <Packs key={campaignId} campaignId={campaignId} />
    </SettingsSection>
  );
}
