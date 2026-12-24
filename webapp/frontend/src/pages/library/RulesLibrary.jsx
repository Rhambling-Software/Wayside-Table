/**
 * LIB-1 · The rules library (#1241, lane6f.html; D305 to D309).
 *
 * What the server has loaded, a game system at a time, outside any campaign:
 * stage 1's kinds, filters and numbered list (`wiki/rulesBrowse.jsx`) over the
 * server's own packs, never a campaign's. Anyone signed in may open it (D305);
 * the GM-only records are in it for an administrator and for anyone who runs a
 * campaign of that system (D306) — the server decides, `gm_visible` says so.
 *
 * An opened record offers two things (D308, D309): "Use it in a campaign…",
 * the user's own campaigns that play that system, where it opens with "Make it
 * ours" and "Add to a sheet" at hand; and "Copy a link to it", an address that
 * opens this page with the row open. `system`, `kind`, `page`, `lvlmin`,
 * `lvlmax`, `pack`, `q` and `open` are all in the URL.
 */

import { useEffect, useId, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Busy, Button, Doc, Field, Icon, InlineError, Label, Modal } from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { fetchCampaigns } from "../../api/campaigns.js";
import {
  fetchReferenceEntry,
  fetchRuleKinds,
  fetchRulesLibrary,
  fetchRulesFilters,
  fetchRulesPage,
  listPacks,
} from "../../api/contentPacks.js";
import { searchRules } from "../../api/handouts.js";
import { FoundLine, Hit, KindOpen, KindsGrid, useRulesBrowse, useRulesSearch } from "../wiki/rulesBrowse.jsx";
import "../wiki/Rules.css";

const LEAD =
  "What this server has loaded, game system by game system. A campaign looks things up here, and adds its own packs on top.";

/* ── Use it in a campaign… ────────────────────────────────────────────── */

/** The user's live campaigns that play `system`, with their part in each. */
export function campaignsPlaying(campaigns, system) {
  return (campaigns ?? []).filter((c) => {
    if (c.is_archived) return false;
    const ref = c.game_system_ref;
    return (c.game_system_id ?? ref?.id) === system.id || ref?.key === system.key;
  });
}

const partIn = (c) => (c.my_role === "gm" ? "You run it" : c.my_role === "player" ? "You play" : null);

/** Where an entry opens inside a campaign's Rules page. */
export const inCampaignPath = (campaignId, entry) =>
  `/campaigns/${campaignId}/wiki/rules?${new URLSearchParams({ kind: entry.kind, q: entry.name, open: entry.id })}`;

function UseInCampaign({ entry, system, onClose }) {
  const [state, setState] = useState({ for: null, campaigns: [], failed: false });
  const [attempt, setAttempt] = useState(0);
  const entryId = entry?.id ?? null;
  useEffect(() => {
    if (!entryId) return undefined;
    let gone = false;
    fetchCampaigns()
      .then((campaigns) => !gone && setState({ for: `${entryId}|${attempt}`, campaigns, failed: false }))
      .catch(() => !gone && setState({ for: `${entryId}|${attempt}`, campaigns: [], failed: true }));
    return () => {
      gone = true;
    };
  }, [entryId, attempt]);

  const ready = state.for === `${entryId}|${attempt}`;
  const playing = ready ? campaignsPlaying(state.campaigns, system) : [];
  return (
    <Modal
      open={Boolean(entry)}
      onClose={onClose}
      title={`Use “${entry?.name ?? ""}” in a campaign`}
      actions={<Button onClick={onClose}>Cancel</Button>}
    >
      {!ready ? (
        <Busy>Loading your campaigns…</Busy>
      ) : state.failed ? (
        <InlineError onRetry={() => setAttempt((n) => n + 1)}>Your campaigns didn’t load.</InlineError>
      ) : playing.length === 0 ? (
        <p style={{ margin: 0 }}>None of your campaigns play {system.name}.</p>
      ) : (
        <>
          <p style={{ margin: "0 0 var(--sp-3)" }}>
            Your campaigns that play {system.name}. It opens there, where you can make it the campaign’s own or add it
            to a sheet.
          </p>
          <ul className="qbw qbw-rows">
            {playing.map((c) => (
              <li key={c.id} className="qbw-row">
                <span className="qbw-row__main">
                  <Link className="textlink" to={inCampaignPath(c.id, entry)}>
                    {c.name}
                  </Link>{" "}
                  {partIn(c) && <span className="faint">{partIn(c)}</span>}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Modal>
  );
}

/* ── Copy a link to it ────────────────────────────────────────────────── */

/** The address that opens this page with `entry` open. */
export const libraryLink = (system, entry, current = new URLSearchParams()) => {
  const link = new URLSearchParams({
    system: system.key,
    kind: entry.kind,
    q: entry.name,
    open: entry.id,
  });
  // The system's filters and the sort in force carry too (#1242).
  for (const [k, v] of current) if ((k.startsWith("f_") || k === "sort") && v) link.set(k, v);
  return `${window.location.origin}/rules?${link}`;
};

/* ── The page ─────────────────────────────────────────────────────────── */

export default function RulesLibrary() {
  const { user } = useAuth();
  const searchId = useId();
  const [params, setParams] = useSearchParams();

  const [lib, setLib] = useState({ status: "busy", systems: [], packs: [] });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([fetchRulesLibrary({ signal: ctrl.signal }), listPacks({ scope: "instance" }).catch(() => [])])
      .then(([data, packs]) => setLib({ status: "done", systems: data?.systems ?? [], packs: packs ?? [] }))
      .catch((err) => {
        if (err?.name !== "AbortError") setLib({ status: "failed", systems: [], packs: [] });
      });
    return () => ctrl.abort();
  }, [attempt]);

  const wanted = params.get("system");
  const system = lib.systems.find((s) => s.key === wanted) ?? lib.systems[0] ?? null;
  const systemKey = system?.key ?? null;
  const gm = Boolean(system?.gm_visible);

  const [value, setValue] = useState("");
  const [useIt, setUseIt] = useState(null);
  const [copied, setCopied] = useState({ id: null, fallback: null });

  const search = useRulesSearch({
    enabled: Boolean(system),
    scope: systemKey,
    value,
    run: (q, signal) => searchRules(systemKey, null, q, { signal }),
  });
  const { query, asking, answered, answer } = search;

  const copyLink = async (e) => {
    const link = libraryLink(system, e, params);
    try {
      await navigator.clipboard.writeText(link);
      setCopied({ id: e.id, fallback: null });
    } catch {
      setCopied({ id: e.id, fallback: link });
    }
  };

  const entry = {
    scope: systemKey,
    load: (id, signal) => fetchReferenceEntry(id, { signal }),
    actions: (e) => (
      <>
        <Button size="sm" onClick={() => setUseIt(e)}>
          <Icon name="campaigns" /> Use it in a campaign…
        </Button>
        <button type="button" className="linkish" onClick={() => copyLink(e)}>
          Copy a link to it
        </button>
        <span role="status" aria-live="polite" className="faint">
          {copied.id === e.id && !copied.fallback ? "Link copied" : ""}
        </span>
        {copied.id === e.id && copied.fallback && (
          <input
            className="field"
            readOnly
            aria-label="Link to it"
            value={copied.fallback}
            onFocus={(ev) => ev.target.select()}
          />
        )}
      </>
    ),
  };

  const browse = useRulesBrowse({
    enabled: Boolean(system),
    scope: String(systemKey),
    keep: ["system"],
    fetchKinds: (signal) => fetchRuleKinds(systemKey, null, { signal }),
    fetchPage: ({ signal, ...args }) => fetchRulesPage(systemKey, null, { ...args, signal }),
    fetchFilters: ({ signal, ...args }) => fetchRulesFilters(systemKey, null, { ...args, signal }),
  });
  const { kind, open, setOpen } = browse;

  const chooseSystem = (key) => {
    setValue("");
    setParams({ system: key });
  };

  const licence = lib.packs.filter((p) => p.status === "active" && p.system_key === systemKey);

  let results = null;
  if (asking && !answered) results = <Busy>Searching…</Busy>;
  else if (answered && answer.failed)
    results = <InlineError onRetry={search.retry}>The search did not answer.</InlineError>;
  else if (answered && !answer.items.length)
    results = <p className="rules__none">Nothing in the rules for “{query}”.</p>;
  else if (answered)
    results = (
      <>
        <Label>Rules · {answer.items.length}</Label>
        <ul className="rules__hits">
          {answer.items.map((r) => (
            <Hit key={r.id} r={r} open={open === r.id} onToggle={setOpen} entry={entry} />
          ))}
        </ul>
      </>
    );

  let body;
  if (lib.status === "busy") body = <Busy>Loading the rules…</Busy>;
  else if (lib.status === "failed")
    body = <InlineError onRetry={() => setAttempt((n) => n + 1)}>The rules library did not load.</InlineError>;
  else if (!system)
    body = (
      <p className="muted">
        No rules are loaded on this server yet.{" "}
        {user?.is_admin ? (
          <>
            Load a starter pack in{" "}
            <Link className="textlink" to="/admin/packs">
              Admin → Content packs
            </Link>
            .
          </>
        ) : (
          "An admin loads them in Admin → Content packs."
        )}
      </p>
    );
  else
    body = (
      <>
        {lib.systems.length > 1 && (
          <div className="row-wrap libsys" role="group" aria-label="Game system">
            {lib.systems.map((s) => (
              <Button key={s.key} size="sm" aria-pressed={s.key === systemKey} onClick={() => chooseSystem(s.key)}>
                {s.name}
              </Button>
            ))}
          </div>
        )}
        {kind ? (
          <KindOpen {...browse.kindOpen} entry={entry} />
        ) : (
          <>
            <Field
              className="rules__search"
              id={searchId}
              type="search"
              label={
                <>
                  <Icon name="search" /> Search the library
                </>
              }
              value={value}
              onChange={(e) => {
                setValue(e.target.value);
                setOpen(null);
              }}
            />
            <FoundLine n={answered && !answer.failed ? answer.items.length : null} />
            <div className="rules__out">
              {results}
            </div>
            {!asking && <KindsGrid kinds={browse.kinds} gm={gm} onRetry={browse.retryKinds} onOpen={browse.openKind} />}
          </>
        )}
        {licence.length > 0 && (
          <div className="rules__licence faint">
            {licence.map((p) => (
              <p key={p.id}>
                {p.name}
                {p.licence?.name ? ` · used under the ${p.licence.name}` : ""}
                {p.licence?.notice ? `: “${p.licence.notice.trim()}”` : "."}
              </p>
            ))}
            <p>
              <Link to="/licences">Licences &amp; notices</Link>
            </p>
          </div>
        )}
        <UseInCampaign entry={useIt} system={system} onClose={() => setUseIt(null)} />
      </>
    );

  return (
    <Doc className="qb qb-wiki" label="This instance" title="Rules library" lead={LEAD}>
      {body}
    </Doc>
  );
}
