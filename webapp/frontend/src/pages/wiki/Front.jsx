/**
 * Front — the wiki's front page and search (WIKI-1, lane 8 PR P1, #734).
 *
 * Design A's screen 6, in the shell: search first, then "Where the party is"
 * (IS-124's map half, `WhereParty.jsx`, lane 8 page P7), "Recently revealed
 * or updated" (the top of Recent changes, D60),
 * "People you've met", and Browse by group. Only the GM's copy carries
 * "Waiting for you" and Wiki health's counts.
 *
 * It replaces `WikiFront.jsx` (`CampaignStoryline` until D47 split the story
 * off it), which this PR deletes along with its test.
 *
 * **What is simplified from the drawing, and why:**
 * - Wiki health's fold shows only the five counts; "The full page" opens
 *   WIKI-16 (lane 8 PR P4) for the lists and their fixes.
 * - "Waiting for you" reads real proposal titles and summaries, but not the
 *   drawing's session timestamp or "Probably the same person" — that needs
 *   fields `GET /lore/proposals` does not carry, and PR P1 makes no backend
 *   change. It is still the *first* of the real queue, not a second copy of
 *   it (IS-203) — the count is the same count `/wiki/proposals` shows, and
 *   the rows link there.
 * - Browse by group's counts and "People you've met" both read from one
 *   fetch of the campaign's lore list, capped at the list endpoint's default
 *   200 — accurate for every campaign the redesign's own fixtures reach, and
 *   the same limitation `WikiFront.jsx` had before this.
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Columns,
  Doc,
  Fold,
  Icon,
  List,
  Search,
  Section,
  useAsync,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import {
  fetchLoreEntriesPage,
  fetchLoreProposals,
  fetchLoreSuggestions,
  fetchMembers,
  fetchRelationshipProposals,
  fetchWikiHealth,
  fetchWikiRecent,
} from "../../api/campaigns.js";
import { fetchSessions } from "../../api/sessions.js";
import { agoText } from "../discussions/talk.js";
import { plural } from "../../utils/when.js";
import { sessionLabel, SUGGESTED_WIKI_UPDATES, WIKI } from "../../vocabulary.js";
import { GROUP_ICON, WIKI_GROUPS, groupOfType } from "../../wiki/entryGroups.js";
import { PreviewCard, displayTitle } from "../../wiki/PreviewCard.jsx";
import { WIKI_SEARCH_KINDS, useWikiSearch } from "../../wiki/useWikiSearch.js";
import { searchPagePath } from "../../utils/searchPage.js";
import { useRulePeek } from "../../components/rulePeek/useRulePeek.jsx";
import WhereParty from "./WhereParty.jsx";
import { plainWikiText } from "../../wiki/plainWikiText.js";
import "./Front.css";

/* ── Browse by group ──────────────────────────────────────────────────────── */

function GroupList({ campaignId, entries }) {
  const counts = useMemo(() => {
    const by = Object.fromEntries(WIKI_GROUPS.map((g) => [g, 0]));
    for (const e of entries) {
      const g = groupOfType(e.entry_type);
      if (g) by[g] += 1;
    }
    return by;
  }, [entries]);
  // Quests are the drawing's seventh row (lane 6b's Browse by group). A quest
  // is a page of its own type with no group above; the quest log is where
  // they are listed (#1020).
  const quests = useMemo(() => entries.filter((e) => e.entry_type === "quest").length, [entries]);

  return (
    <nav aria-label="Browse by group" className="wiki-groups">
      <ul className="list">
        {WIKI_GROUPS.map((g) => (
          <li key={g}>
            <Link className="linkish row-wrap" to={`/campaigns/${campaignId}/wiki/g/${g}`}>
              <Icon name={GROUP_ICON[g]} />
              <span>{g}</span>
              <span className="faint">{counts[g]}</span>
            </Link>
          </li>
        ))}
        <li>
          <Link className="linkish row-wrap" to={`/campaigns/${campaignId}/wiki/quests`}>
            <Icon name="quests" />
            <span>Quests</span>
            <span className="faint">{quests}</span>
          </Link>
        </li>
      </ul>
    </nav>
  );
}

/* ── Recently revealed or updated (D60: the top of Recent changes) ───────── */

function RecentChanges({ campaignId, recent, members }) {
  const nameOf = (userId) => members.find((m) => m.user_id === userId)?.display_name ?? "Someone";
  // "Dana started it", never "Dana new page it": each kind as a verb.
  const VERB = { created: "started", updated: "updated", renamed: "renamed", merged: "merged", revealed: "revealed" };

  if (recent.status === "idle" || recent.busy) return <Busy>Loading…</Busy>;
  if (recent.failed) {
    return (
      <Banner kind="warn" title="Recent changes could not be loaded" actions={<Button size="sm" onClick={recent.retry}>Try again</Button>}>
        Nothing in the wiki has been lost.
      </Banner>
    );
  }
  const items = recent.status === "done" ? recent.result?.items ?? [] : [];
  if (items.length === 0) return <p className="muted">Nothing yet.</p>;
  return (
    <>
      <List>
        {items.map((c) => (
          <li key={c.id} className={c.is_gm_only ? "wiki-recent--gm" : undefined}>
            <div className="list__main">
              <div className="list__title">
                <Link className="linkish" to={`/campaigns/${campaignId}/wiki/${c.lore_entry_id}`}>
                  {c.title}
                </Link>
              </div>
              <div className="list__sub">
                {nameOf(c.actor_id)} {VERB[c.kind] ?? "changed"} it · {agoText(c.created_at)}
                {c.is_gm_only && <Chip kind="gm" icon="gm-only" className="wiki-recent__chip">GM only</Chip>}
              </div>
            </div>
          </li>
        ))}
      </List>
      {/* WIKI-17 is P2's (lane 8 PR P2) — the front page's own top six now
          leads on to the full, filterable feed. */}
      <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
        <Link className="btn btn--sm btn--ghost" to={`/campaigns/${campaignId}/wiki/recent`}>
          All recent changes
        </Link>
      </div>
    </>
  );
}

/* ── People you've met (appearances ∩ page audience) ──────────────────────── */

function peopleMet(entries, sessions) {
  const numberOf = new Map(sessions.map((s) => [s.id, s.number]));
  return entries
    .filter((e) => groupOfType(e.entry_type) === "People" && e.entry_type !== "player_character")
    .map((e) => {
      const numbers = (e.session_appearance_ids ?? []).map((id) => numberOf.get(id)).filter((n) => n != null);
      return { entry: e, last: numbers.length ? Math.max(...numbers) : null };
    })
    .filter((x) => x.last != null)
    .sort((a, b) => b.last - a.last || displayTitle(a.entry).localeCompare(displayTitle(b.entry)))
    .slice(0, 6);
}

/* ── Waiting for you (GM only; the first of Suggested wiki updates) ───────── */

function WaitingForYou({ campaignId, proposals, relProposals, suggestions = [], error }) {
  const count = proposals.length + relProposals.length + suggestions.length;
  const rows = [
    ...proposals.slice(0, 3).map((p) => ({
      key: `e-${p.id}`,
      what: "New page",
      title: p.title,
      line: plainWikiText(p.summary),
      // Not linked to the entry itself: a pending proposal isn't a page yet
      // (a GM's own `GET /lore/{id}` 404s on one, `headline 11`'s fix), and
      // reviewing it is `/wiki/proposals`' job (WIKI-10, P4), not a page of
      // its own.
    })),
    ...suggestions.slice(0, Math.max(0, 3 - proposals.length)).map((s) => ({
      key: `s-${s.id}`,
      what: `${s.suggested_by?.name ?? "A player"} suggests`,
      title: s.entry_title,
      href: `/campaigns/${campaignId}/wiki/${s.lore_entry_id}/draft?suggestion=${s.id}`,
    })),
    ...relProposals.slice(0, Math.max(0, 3 - proposals.length - suggestions.length)).map((r) => ({
      key: `r-${r.id}`,
      what: "New relationship",
      title: `${r.from_entry_title ?? "?"} → ${r.to_entry_title ?? "?"}`,
      line: r.relationship_type,
    })),
  ];
  return (
    <Section title={`Waiting for you · ${count}`}>
      {error && <p className="faint">{error}</p>}
      {rows.length > 0 && (
        <ul className="list">
          {rows.map((r) => (
            <li key={r.key}>
              <div className="list__main">
                <div className="list__title">
                  <span className="label">{r.what}</span>{" "}
                  {r.href ? (
                    <Link className="linkish" to={r.href}>
                      {r.title}
                    </Link>
                  ) : (
                    r.title
                  )}
                </div>
                {r.line && <div className="list__sub">{r.line}</div>}
              </div>
            </li>
          ))}
        </ul>
      )}
      {count === 0 && !error ? (
        <p className="muted">Nothing waiting.</p>
      ) : (
        // Only offered when there is something to review — with nothing
        // waiting the link had nowhere useful to send a reader, and its
        // button padding sat viewed against "Nothing waiting."'s flush left
        // edge as a stray indent.
        <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
          <Link className="btn btn--sm btn--ghost" to={`/campaigns/${campaignId}/wiki/proposals`}>
            Review them in {SUGGESTED_WIKI_UPDATES}
          </Link>
        </div>
      )}
    </Section>
  );
}

/* ── Wiki health's fold (GM only; the counts, not the lists — P4) ─────────── */

function HealthFold({ health }) {
  if (health.status !== "done") return null;
  const h = health.result;
  if (!h) return null;
  const n = (list) => list?.length ?? 0;
  return (
    <Fold
      // `.fold`'s own rule and top margin (`Fold.css`) are for the shape it
      // was built for — sitting directly under `.doc` with no heading of its
      // own above it (Home's archived campaigns). Here it is the body of a
      // `Section` that already drew "Wiki health" as an `<h2>`, so that rule
      // and gap only doubled up under the heading; `wiki-health-fold`
      // (Front.css) zeroes them, the same way `.doc > .fold:first-child`
      // already does for the other shape.
      className="wiki-health-fold"
      summary={`${n(h.wanted)} wanted · ${n(h.unlinked_mentions)} unlinked · ${plural(n(h.orphans), "orphan")} · ${plural(n(h.possible_duplicates), "possible duplicate")} · ${n(h.stale)} stale`}
    />
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function Front() {
  const { id: campaignId } = useParams();
  const navigate = useNavigate();
  const { gm, known } = useIsGm(campaignId);
  const search = useWikiSearch(campaignId);
  // The box's own results, and the page behind them (#1033): three of a kind
  // here, then "All 14 in Wiki" and "See all" — which, from this box, means
  // the wiki and the rules, the two kinds it searches. Enter goes there too.
  // A rule has no page of its own, so choosing one opens it in place.
  const rulePeek = useRulePeek(campaignId);
  const resultsAt = (kinds) => searchPagePath(campaignId, search.value, { kinds });
  const searchProps = {
    ...search,
    onOpen: (r, from) => rulePeek.open(r, from) || (r.href && navigate(r.href)),
    groupHref: (kind) => resultsAt([kind]),
    seeAllHref: resultsAt(WIKI_SEARCH_KINDS),
    onSubmit: () => navigate(resultsAt(WIKI_SEARCH_KINDS)),
    // In the page, not the chrome: the frame leaves a page's anchors alone.
    linkAs: Link,
    children: rulePeek.dialog,
  };

  const core = useAsync(() =>
    Promise.all([
      fetchLoreEntriesPage(campaignId, { limit: 200 }),
      fetchSessions(campaignId),
      fetchMembers(campaignId),
    ]),
  );
  const { run: loadCore } = core;
  useEffect(() => {
    loadCore();
  }, [loadCore, campaignId]);

  const recent = useAsync(() => fetchWikiRecent(campaignId, { limit: 6 }));
  const { run: loadRecent } = recent;
  useEffect(() => {
    loadRecent();
  }, [loadRecent, campaignId]);

  const [proposals, setProposals] = useState([]);
  const [relProposals, setRelProposals] = useState([]);
  const [suggestions, setSuggestions] = useState([]);
  const [proposalsError, setProposalsError] = useState(null);
  const health = useAsync(() => fetchWikiHealth(campaignId));
  const { run: loadHealth } = health;

  useEffect(() => {
    if (!gm) return;
    Promise.all([
      fetchLoreProposals(campaignId),
      fetchRelationshipProposals(campaignId),
      // Players' changes (IS-054) are in the same queue and its count; one
      // that can't be read leaves the rest of "Waiting for you" standing.
      fetchLoreSuggestions(campaignId).catch(() => []),
    ])
      .then(([e, r, s]) => {
        setProposals(e ?? []);
        setRelProposals(r ?? []);
        setSuggestions(s ?? []);
        setProposalsError(null);
      })
      .catch(() => setProposalsError("Couldn't load suggested wiki updates."));
    loadHealth();
  }, [campaignId, gm, loadHealth]);

  if (core.status === "idle" || core.busy) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={WIKI}>
        <Busy>Loading the wiki…</Busy>
      </Doc>
    );
  }

  if (core.failed) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={WIKI}>
        <Banner kind="warn" title="The wiki did not load" actions={<Button onClick={core.retry}>Try again</Button>}>
          Something went wrong on our side, and nothing in the wiki is lost.
        </Banner>
      </Doc>
    );
  }

  const [entriesPage, sessions, members] = core.result;
  const entries = entriesPage.items;
  const lead = `What the table has written down, and everything ${gm ? "you have" : "the GMs have"} revealed.`;

  if (entries.length === 0) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={WIKI} lead={lead}>
        <p className="muted">
          {gm
            ? "Nothing is written down yet. Pages appear here as you write them, and as you approve what each recording suggests."
            : "Nothing is written down yet. Pages appear here as the GMs write them and as the story goes."}
        </p>
        {gm && (
          <div className="row-wrap" style={{ marginTop: "var(--sp-4)" }}>
            <Link className="btn btn--primary" to={`/campaigns/${campaignId}/wiki/new`}>
              <Icon name="add" /> Write the first page
            </Link>
          </div>
        )}
        <Section title="Search">
          <Search
            {...searchProps}
            placeholder="Search the wiki and the rules"
            label="Search the wiki and the rules"
            className="wiki-search"
          />
        </Section>
      </Doc>
    );
  }

  const met = peopleMet(entries, sessions);

  const main = (
    <>
      <Section title="Search the wiki and the rules" first>
        <Search
          {...searchProps}
          placeholder="A name, a place, a thing or a rule"
          label="Search the wiki and the rules"
          // The results open under the box, at its width (Front.css, #1020).
          className="wiki-search"
        />
      </Section>
      <WhereParty campaignId={campaignId} sessions={sessions} />
      <Section
        title="Recently revealed or updated"
      >
        <RecentChanges campaignId={campaignId} recent={recent} members={members} />
      </Section>
      {met.length > 0 && (
        <Section title={gm ? "People the party has met" : "People you’ve met"}>
          <List>
            {met.map(({ entry, last }) => (
              <PreviewCard
                key={entry.id}
                entry={entry}
                campaignId={campaignId}
                meta={<span className="faint">Last seen {sessionLabel({ number: last })}</span>}
              />
            ))}
          </List>
        </Section>
      )}
    </>
  );

  const side = (
    <>
      <Section title="Browse by group">
        <GroupList campaignId={campaignId} entries={entries} />
      </Section>
      {gm && known && (
        <>
          <WaitingForYou
            campaignId={campaignId}
            proposals={proposals}
            relProposals={relProposals}
            suggestions={suggestions}
            error={proposalsError}
          />
          <Section
            title="Wiki health"
            head={
              <Link className="btn btn--sm btn--ghost" to={`/campaigns/${campaignId}/wiki/health`}>
                The full page
              </Link>
            }
          >
            <HealthFold health={health} />
          </Section>
        </>
      )}
    </>
  );

  return (
    <Doc className="qb qb-wiki" label={WIKI} title={WIKI} lead={lead} full>
      <Columns side={side}>{main}</Columns>
    </Doc>
  );
}
