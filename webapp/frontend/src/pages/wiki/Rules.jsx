/**
 * Rules & bestiary (WIKI-15, lane 8 page P6, #734; the drawing's `rules`,
 * 6d:677-710). "The largest pipe with no tap": the game system's content
 * packs, searched from a chapter of the wiki (IS-067, IS-171), every hit
 * tagged as rules so it never passes for the story.
 *
 *   - A rule opens with its source cited (IS-176); a creature as a stat block
 *     (IS-175). Both from `GET /reference/{id}` (API-009).
 *   - "Make it ours" (IS-068, GM only): a new page that keeps a link back to
 *     its rules entry — lane 8 PR 5's `POST /reference/{id}/make-ours`.
 *   - "Add to a sheet ▾" (IS-433, lane 11 PR 14): onto a character or block
 *     the reader may edit (`AddToSheet.jsx`); no menu when there is none.
 *   - House rules are ordinary pages (IS-069), in Lore.
 *   - The licence line at the foot (IS-178, IS-392, D64): each loaded pack's
 *     licence and the notice it requires, shown to members here and on no
 *     public page.
 *   - No rules loaded: where a GM loads a pack.
 *
 * No new server: the search and the read are API-008 and API-009. "Ask the
 * rules" (IS-189) is deferred and not drawn.
 */

import { useEffect, useId, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Field,
  Icon,
  InlineError,
  KV,
  Label,
  Modal,
  Section,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchCampaign } from "../../api/campaigns.js";
import { fetchReferenceEntry, listPacks } from "../../api/contentPacks.js";
import { makeRuleOurs, searchRules } from "../../api/handouts.js";
import { CONTENT_PACKS, RULES_AND_BESTIARY } from "../../vocabulary.js";
import { AddToSheet } from "./AddToSheet.jsx";
import "./Rules.css";

const DEBOUNCE_MS = 250;

/** "Creature 2", "Condition", "Skill action". */
function kindWord(r) {
  const k = String(r.kind ?? "").replace(/_/g, " ");
  const word = k ? k[0].toUpperCase() + k.slice(1) : "Rule";
  return r.level != null ? `${word} ${r.level}` : word;
}

/** The packs this campaign's rules come from: the instance's for its game
 *  system, and its own. Active ones only — a disabled pack is out of every
 *  search, so its licence line would be about nothing on the page. */
async function loadPacks(campaignId, systemKey) {
  const [instance, own] = await Promise.all([
    listPacks({ scope: "instance" }).catch(() => []),
    listPacks({ scope: "campaign", campaignId }).catch(() => []),
  ]);
  return [...(instance ?? []), ...(own ?? [])].filter((p) => p.status === "active" && p.system_key === systemKey);
}

/* ── One entry, open ──────────────────────────────────────────────────── */

function statValue(v) {
  if (Array.isArray(v)) return v.join(", ");
  if (v && typeof v === "object") return Object.entries(v).map(([k, x]) => `${k} ${x}`).join(", ");
  return String(v);
}

const humanKey = (key) => {
  const s = String(key).replace(/_/g, " ");
  return s.length <= 3 ? s.toUpperCase() : s[0].toUpperCase() + s.slice(1);
};

function sourceLine(entry) {
  const ref = entry.source_ref ?? {};
  const book = ref.book || ref.title || ref.source || null;
  const page = ref.page != null ? `p. ${ref.page}` : null;
  return [book, page, entry.source?.pack_name].filter(Boolean).join(" · ");
}

function EntryOpen({ campaignId, hit, gm, onMakeOurs }) {
  const [state, setState] = useState({ id: null, entry: null, failed: false });
  useEffect(() => {
    const ctrl = new AbortController();
    fetchReferenceEntry(hit.id, { campaignId, signal: ctrl.signal })
      .then((entry) => setState({ id: hit.id, entry, failed: false }))
      .catch((err) => {
        if (err?.name !== "AbortError") setState({ id: hit.id, entry: null, failed: true });
      });
    return () => ctrl.abort();
  }, [campaignId, hit.id]);

  if (state.id !== hit.id) return <Busy>Opening it…</Busy>;
  if (state.failed) return <p className="muted">It did not open. Close it and try again.</p>;
  const e = state.entry;
  // A stat envelope, `{system, schema_version, values}` (reference/adapters).
  const values = e.stats && typeof e.stats.values === "object" ? e.stats.values : null;
  const stats = values ? Object.entries(values).filter(([, v]) => v != null && v !== "") : [];
  const creature = e.kind === "creature" && stats.length > 0;
  const paragraphs = String(e.body_md || e.summary || "")
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean);
  return (
    <div className={creature ? "rule-open rule-open--creature" : "rule-open"}>
      {creature ? (
        <div className="statblock">
          <div className="statblock__head">
            <b>{e.name}</b>
            <span>{kindWord(e)}</span>
          </div>
          {e.traits?.length > 0 && (
            <div className="statblock__traits">
              {e.traits.map((t) => (
                <span key={t} className="statblock__trait">
                  {t}
                </span>
              ))}
            </div>
          )}
          <KV rows={stats.map(([k, v]) => [humanKey(k), statValue(v)])} />
        </div>
      ) : null}
      {paragraphs.map((p, i) => (
        <p key={i}>{p}</p>
      ))}
      <p className="faint rule-open__src">{sourceLine(e)}</p>
      <div className="rule-open__acts">
        <AddToSheet campaignId={campaignId} entry={e} />
        {gm && (
          <Button size="sm" onClick={() => onMakeOurs(e)}>
            Make it ours
          </Button>
        )}
      </div>
    </div>
  );
}

/* ── Make it ours (IS-068) ────────────────────────────────────────────── */

function MakeOursDialog({ entry, campaignId, onClose }) {
  const navigate = useNavigate();
  const [title, setTitle] = useState(entry?.name ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const make = async () => {
    setBusy(true);
    setError(null);
    try {
      const made = await makeRuleOurs(entry.id, campaignId, title.trim());
      navigate(`/campaigns/${campaignId}/wiki/${made.lore_entry_id}`);
    } catch (err) {
      setError(err?.message || "The page was not made. Try again.");
      setBusy(false);
    }
  };
  return (
    <Modal
      open={Boolean(entry)}
      onClose={onClose}
      title={`Make “${entry?.name ?? ""}” ours`}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={make} busy={busy} why={!title.trim() ? "Give it a name." : undefined}>
            Make it ours
          </Button>
        </>
      }
    >
      <Field label="Its name here" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
      <p style={{ margin: 0 }}>
        A new page in the wiki, for the GMs until you share it, starting from this entry. It keeps a link back to the rules
        entry.
      </p>
      {error && <InlineError>{error}</InlineError>}
    </Modal>
  );
}

/* ── The page ─────────────────────────────────────────────────────────── */

export default function Rules() {
  const { id: campaignId } = useParams();
  const { gm } = useIsGm(campaignId);
  const searchId = useId();

  const [setup, setSetup] = useState({ status: "busy", systemKey: null, loaded: false, packs: [] });
  const [attempt, setAttempt] = useState(0);
  const [value, setValue] = useState("");
  const [answer, setAnswer] = useState({ key: null, items: [], failed: false });
  const [searchTry, setSearchTry] = useState(0);
  const [open, setOpen] = useState(null);
  const [ours, setOurs] = useState(null);

  useEffect(() => {
    let gone = false;
    (async () => {
      try {
        const campaign = await fetchCampaign(campaignId);
        const systemKey = campaign?.game_system_ref?.key ?? null;
        if (!systemKey) {
          if (!gone) setSetup({ status: "done", systemKey: null, loaded: false, packs: [] });
          return;
        }
        const [probe, packs] = await Promise.all([
          searchRules(systemKey, campaignId, "", { limit: 1 }),
          loadPacks(campaignId, systemKey),
        ]);
        if (!gone) setSetup({ status: "done", systemKey, loaded: (probe ?? []).length > 0, packs });
      } catch {
        if (!gone) setSetup({ status: "failed", systemKey: null, loaded: false, packs: [] });
      }
    })();
    return () => {
      gone = true;
    };
  }, [campaignId, attempt]);

  const query = value.trim();
  const asking = setup.loaded && query.length >= 2;
  const key = asking ? `${setup.systemKey}|${query}|${searchTry}` : null;

  useEffect(() => {
    if (!asking) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      searchRules(setup.systemKey, campaignId, query, { signal: ctrl.signal })
        .then((items) => setAnswer({ key, items: Array.isArray(items) ? items : [], failed: false }))
        .catch((err) => {
          if (err?.name !== "AbortError") setAnswer({ key, items: [], failed: true });
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [asking, setup.systemKey, campaignId, query, key]);

  const answered = key != null && answer.key === key;

  let results = null;
  if (asking && !answered) results = <Busy>Searching…</Busy>;
  else if (answered && answer.failed)
    results = <InlineError onRetry={() => setSearchTry((n) => n + 1)}>The search did not answer.</InlineError>;
  else if (answered && !answer.items.length)
    results = <p className="rules__none">Nothing in the rules for “{query}”.</p>;
  else if (answered)
    results = (
      <>
        <Label>Rules · {answer.items.length}</Label>
        <ul className="rules__hits">
          {answer.items.map((r) => (
            <li key={r.id} className="rules__hit">
              <div className="rules__top">
                <button
                  type="button"
                  className="linkish rules__name"
                  aria-expanded={open === r.id}
                  onClick={() => setOpen(open === r.id ? null : r.id)}
                >
                  {r.name}
                </button>
                <Chip kind="on">Rules</Chip>
                <Chip>{kindWord(r)}</Chip>
                {r.visibility === "gm" && <Chip kind="gm">GM only</Chip>}
              </div>
              {r.summary && <p className="rules__sum">{r.summary}</p>}
              <p className="faint rules__src">{r.source?.pack_name}</p>
              {open === r.id && <EntryOpen campaignId={campaignId} hit={r} gm={gm} onMakeOurs={setOurs} />}
            </li>
          ))}
        </ul>
      </>
    );

  let body;
  if (setup.status === "busy") body = <Busy>Loading the rules…</Busy>;
  else if (setup.status === "failed")
    body = (
      <Banner kind="warn" title="The rules did not load" actions={<Button onClick={() => setAttempt((n) => n + 1)}>Try again</Button>}>
        Nothing has changed.
      </Banner>
    );
  else
    body = (
      <>
        <Field
          className="rules__search"
          id={searchId}
          type="search"
          label={
            <>
              <Icon name="search" /> Search the rules
            </>
          }
          value={value}
          disabled={!setup.loaded}
          onChange={(e) => {
            setValue(e.target.value);
            setOpen(null);
          }}
        />
        <div className="rules__out" aria-live="polite">
          {setup.loaded ? (
            results
          ) : (
            <p className="muted">
              No rules loaded yet. A GM loads a game system’s content pack in{" "}
              {gm ? (
                <Link className="textlink" to={`/campaigns/${campaignId}/settings/packs`}>Settings → {CONTENT_PACKS}</Link>
              ) : (
                `Settings → ${CONTENT_PACKS}`
              )}
              .
            </p>
          )}
        </div>
        {setup.loaded && (
          <Section title="House rules">
            <p className="rules__house">
              House rules are ordinary pages. <Link className="textlink" to={`/campaigns/${campaignId}/wiki/g/Lore`}>Lore</Link>
            </p>
          </Section>
        )}
        {setup.packs.length > 0 && (
          <div className="rules__licence faint">
            {setup.packs.map((p) => (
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
      </>
    );

  return (
    <Doc
      className="qb qb-wiki"
      label={`The wiki · ${RULES_AND_BESTIARY}`}
      title={RULES_AND_BESTIARY}
      lead="The game system’s rules and creatures, from its content pack, and this table’s house rules."
      meta={
        gm ? (
          <Link className="btn btn--ghost btn--sm" to={`/campaigns/${campaignId}/wiki/new`}>
            <Icon name="add" /> A house rule
          </Link>
        ) : undefined
      }
    >
      {body}
      {ours && <MakeOursDialog entry={ours} campaignId={campaignId} onClose={() => setOurs(null)} />}
    </Doc>
  );
}
