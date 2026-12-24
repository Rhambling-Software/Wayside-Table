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
 * Browse (#1240, lane6e.html): with the box empty, the kinds with counts; a
 * kind opens as an A to Z list, a numbered page at a time, with level, pack and
 * in-kind search filters. All of it is in the URL (kind, page, lvlmin, lvlmax,
 * pack, q, and open for the row that is opened). Typing with no kind open
 * searches everything, as before. The browsing pieces are `rulesBrowse.jsx`'s,
 * shared with the server's rules library (#1241), which "The whole library"
 * leads to.
 *
 * No new server: the search and the read are API-008 and API-009. "Ask the
 * rules" (IS-189) is deferred and not drawn.
 */

import { useEffect, useId, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Banner, Busy, Button, Doc, Field, Icon, InlineError, Label, Modal, Section } from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchCampaign } from "../../api/campaigns.js";
import SendToFoundry from "../../components/SendToFoundry.jsx";
import { fetchReferenceEntry, fetchRuleKinds, fetchRulesFilters, fetchRulesPage, listPacks } from "../../api/contentPacks.js";
import { makeRuleOurs, searchRules } from "../../api/handouts.js";
import { CONTENT_PACKS, RULES_AND_BESTIARY } from "../../vocabulary.js";
import { AddToSheet } from "./AddToSheet.jsx";
import { FoundLine, Hit, KindOpen, KindsGrid, useRulesBrowse, useRulesSearch } from "./rulesBrowse.jsx";
import "./Rules.css";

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
      setError(err?.message || "Quest Board couldn’t make the page. Try again.");
      setBusy(false);
    }
  };
  return (
    <Modal
      open={Boolean(entry)}
      onClose={onClose}
      title={`Copy “${entry?.name ?? ""}” into the wiki`}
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
        A new wiki page from this entry, for the GMs until you share it. It links back to the rules entry.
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

  const search = useRulesSearch({
    enabled: setup.loaded,
    scope: setup.systemKey,
    value,
    run: (q, signal) => searchRules(setup.systemKey, campaignId, q, { signal }),
  });
  const { query, asking, answered, answer } = search;

  // What an opened record offers here: it can join the campaign's wiki or a sheet.
  const entry = {
    scope: campaignId,
    load: (id, signal) => fetchReferenceEntry(id, { campaignId, signal }),
    actions: (e) => (
      <>
        <AddToSheet campaignId={campaignId} entry={e} />
        {gm && (
          <Button size="sm" onClick={() => setOurs(e)}>
            Make it ours
          </Button>
        )}
        {gm && e.kind === "creature" && (
          <SendToFoundry campaignId={campaignId} sourceType="reference_entry" sourceId={e.id} name={e.name} />
        )}
      </>
    ),
  };

  // Browsing: the kinds, and one kind a page at a time (#1240). The URL holds
  // kind, page, lvlmin, lvlmax, pack, q and open, so Back and a link return to
  // the same place.
  const browse = useRulesBrowse({
    enabled: setup.loaded,
    scope: `${setup.systemKey}|${campaignId}`,
    fetchKinds: (signal) => fetchRuleKinds(setup.systemKey, campaignId, { signal }),
    fetchPage: ({ signal, ...args }) => fetchRulesPage(setup.systemKey, campaignId, { ...args, signal }),
    fetchFilters: ({ signal, ...args }) => fetchRulesFilters(setup.systemKey, campaignId, { ...args, signal }),
  });
  const { kind, open, setOpen } = browse;

  let results = null;
  if (asking && !answered) results = <Busy>Searching…</Busy>;
  else if (answered && answer.failed)
    results = <InlineError onRetry={search.retry}>The search didn’t answer.</InlineError>;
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
  if (setup.status === "busy") body = <Busy>Loading the rules…</Busy>;
  else if (setup.status === "failed")
    body = (
      <Banner kind="warn" title="The rules didn’t load" actions={<Button onClick={() => setAttempt((n) => n + 1)}>Try again</Button>}>
        Nothing has changed.
      </Banner>
    );
  else
    body = (
      <>
        {setup.loaded && kind ? (
          <KindOpen {...browse.kindOpen} entry={entry} />
        ) : (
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
            <FoundLine n={answered && !answer.failed ? answer.items.length : null} />
            <div className="rules__out">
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
            {setup.loaded && !asking && (
              <KindsGrid kinds={browse.kinds} gm={gm} onRetry={browse.retryKinds} onOpen={browse.openKind}>
                <p className="rklib">
                  <Link className="textlink" to={`/rules?system=${encodeURIComponent(setup.systemKey)}`}>
                    The whole library <span aria-hidden="true">›</span>
                  </Link>
                </p>
              </KindsGrid>
            )}
            {setup.loaded && (
              <Section title="House rules">
                <p className="rules__house">
                  House rules are ordinary pages. <Link className="textlink" to={`/campaigns/${campaignId}/wiki/g/Lore`}>Lore</Link>
                </p>
              </Section>
            )}
          </>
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
              <Link to="/licences">Licenses &amp; notices</Link>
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
      lead="The game system’s rules and creatures, and this table’s house rules."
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
