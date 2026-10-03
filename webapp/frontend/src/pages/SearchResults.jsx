/**
 * SearchResults — the page behind the app bar's search (SH-9, #1033):
 * `/campaigns/:id/search?q=…[&kind=…][&transcripts=1]`.
 *
 * The panel under the box shows three of a kind "then a way into the rest".
 * This is the rest: every match, grouped by kind in the same order, each
 * group headed with its name and how many there are.
 *
 * **It is the same search, not a second one.** One request to the route the
 * panel uses, with `full=1` — the same sources through the same permissions,
 * in the same order — so what a player sees here is what the server sent a
 * player, and nothing on this page decides who may see what.
 *
 * **It has no search box** (#593: there is never a second one). The query is
 * in the address, so the page can be linked, reloaded and gone back to; the
 * app bar's box is where it is changed, and Enter there comes here.
 *
 * **Everything it shows is in the address.** `kind` narrows the page to one
 * kind — or several, with commas: the wiki's own box searches the wiki and
 * the rules, and its "See all" means both. The filter is a row of links to
 * those addresses, not a control. It narrows what is drawn, not what is
 * asked for: the one answer carries every kind's count, which is what the
 * row's numbers are, and moving between them asks for nothing.
 *
 * **Transcripts are the GM's, here as in the panel** (D16): the same switch,
 * kept in the address (`transcripts=1`). It is never sent for anybody else —
 * a player who types it into the address gets the page without it rather
 * than the server's refusal — and a GM who is refused all the same (a role
 * that changed in another tab) gets the results without them too.
 *
 * A rules entry has no page of its own, so its row is a button that opens it
 * in place (`useRulePeek`); every other row is a link.
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { Busy, Doc, GROUPS, InlineError, ResultRows, Section, TranscriptSwitch } from "../ui/index.js";
import { fetchCampaigns } from "../api/campaigns.js";
import { searchCampaign } from "../api/search.js";
import { searchPagePath } from "../utils/searchPage.js";
import { useRulePeek } from "../components/rulePeek/useRulePeek.jsx";
import { SEARCH } from "../vocabulary.js";
import "../ui/Tabs/Tabs.css";
import "../components/session/session.css";
import "./SearchResults.css";

/** The server's kinds, in the order it groups them. */
const KINDS = ["session", "person", "wiki", "rule"];
const MIN_QUERY = 2;

/** `?kind=wiki,rule` → the kinds it names, in the server's order; none or all
 *  four is every kind, which is `[]`. A word that is not a kind is dropped. */
function kindsFrom(param) {
  const asked = new Set(
    String(param ?? "")
      .split(",")
      .map((k) => k.trim()),
  );
  const named = KINDS.filter((k) => asked.has(k));
  return named.length === KINDS.length ? [] : named;
}

/** "Wiki", "Wiki and Rules", "Sessions, Wiki and Rules". */
function namesOf(kinds) {
  const names = kinds.map((k) => GROUPS[k]);
  if (names.length < 2) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/**
 * Who is looking, and what the campaign is called — from `GET /api/campaigns`,
 * the read the frame makes on every screen (`useIsGm` says why that costs
 * nothing). `settled` is true once it has answered *or failed*: a page that
 * waits on the role to decide about transcripts must not wait for ever.
 */
function useCampaignAndRole(campaignId) {
  const [state, setState] = useState({ id: null, name: null, gm: false });
  useEffect(() => {
    if (!campaignId) return undefined;
    const ctrl = new AbortController();
    fetchCampaigns({ signal: ctrl.signal })
      .then((list) => {
        const mine = (Array.isArray(list) ? list : []).find((c) => c.id === campaignId);
        setState({ id: campaignId, name: mine?.name ?? null, gm: mine?.my_role === "gm" });
      })
      .catch((err) => {
        if (err?.name !== "AbortError") setState({ id: campaignId, name: null, gm: false });
      });
    return () => ctrl.abort();
  }, [campaignId]);
  const settled = state.id === campaignId;
  return { settled, gm: settled && state.gm, name: settled ? state.name : null };
}

export default function SearchResults() {
  const { id: campaignId } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const peek = useRulePeek(campaignId);
  const { settled, gm, name: campaign } = useCampaignAndRole(campaignId);

  const q = (params.get("q") ?? "").trim();
  const kindParam = params.get("kind");
  const kinds = useMemo(() => kindsFrom(kindParam), [kindParam]);
  const wantsDeep = params.get("transcripts") === "1";

  // The campaign that refused a GM's transcripts, if one has: see the head.
  const [refused, setRefused] = useState(null);
  const deep = wantsDeep && gm && refused !== campaignId;

  const [attempt, setAttempt] = useState(0);
  const [answer, setAnswer] = useState({ key: null, data: null, failed: false });
  const long = q.length >= MIN_QUERY;
  // With `transcripts=1` in the address, who is asking has to be known first:
  // asking without them and then again with them would draw two answers.
  const ready = long && (!wantsDeep || settled);
  const key = ready ? `${campaignId}|${attempt}|${deep ? 1 : 0}|${q}` : null;

  useEffect(() => {
    if (!key) return undefined;
    const ctrl = new AbortController();
    searchCampaign(campaignId, q, { full: true, transcripts: deep, signal: ctrl.signal })
      .then((data) => setAnswer({ key, data, failed: false }))
      .catch((err) => {
        if (err?.name === "AbortError") return;
        if (err?.status === 403 && deep) {
          setRefused(campaignId);
          return;
        }
        setAnswer({ key, data: null, failed: true });
      });
    return () => ctrl.abort();
  }, [key, campaignId, q, deep]);

  const answered = key != null && answer.key === key;
  const data = answered && !answer.failed ? answer.data : null;
  const items = Array.isArray(data?.items) ? data.items : [];
  const counts = data?.by_kind ?? {};
  const rowsOf = (kind) => items.filter((r) => r.kind === kind);
  const countOf = (kind) => Math.max(Number(counts[kind]) || 0, rowsOf(kind).length);
  const total = KINDS.reduce((n, k) => n + countOf(k), 0);

  const shown = kinds.length ? kinds : KINDS;
  const groups = shown
    .map((kind) => ({ kind, rows: rowsOf(kind), count: countOf(kind) }))
    .filter((g) => g.rows.length > 0);

  const at = (only) => searchPagePath(campaignId, q, { kinds: only, transcripts: wantsDeep });
  // The filter: every kind that has matches, and the one the address names
  // even when it has none, so that where you are is always one of the links.
  const filters = [
    { id: "all", label: "All", count: total, to: at(), current: kinds.length === 0 },
    ...(kinds.length > 1
      ? [
          {
            id: "these",
            label: namesOf(kinds),
            count: kinds.reduce((n, k) => n + countOf(k), 0),
            to: at(kinds),
            current: true,
          },
        ]
      : []),
    ...KINDS.filter((k) => countOf(k) > 0 || (kinds.length === 1 && kinds[0] === k)).map((k) => ({
      id: k,
      label: GROUPS[k],
      count: countOf(k),
      to: at([k]),
      current: kinds.length === 1 && kinds[0] === k,
    })),
  ];

  let body;
  if (!q) {
    body = <p className="muted">Nothing to search for yet.</p>;
  } else if (!long) {
    // CA-095, in the panel's own words.
    body = <p className="muted">One more letter. A single one matches most of the campaign.</p>;
  } else if (!answered) {
    body = <Busy>Loading the results…</Busy>;
  } else if (answer.failed) {
    body = <InlineError onRetry={() => setAttempt((n) => n + 1)}>Search is not answering.</InlineError>;
  } else if (total === 0) {
    body = <p className="muted">{campaign ? `Nothing in ${campaign} for “${q}”.` : `Nothing for “${q}”.`}</p>;
  } else {
    body = (
      <>
        <nav className="tabs sess-tabs qb-search__kinds" aria-label="Kinds of result">
          {filters.map((f) => (
            <Link key={f.id} className="tabs__btn" to={f.to} aria-current={f.current ? "page" : undefined}>
              {f.label} <span className="tabs__n">{f.count}</span>
            </Link>
          ))}
        </nav>
        {groups.length === 0 ? (
          <p className="muted">
            Nothing in {namesOf(shown)} for “{q}”.
          </p>
        ) : (
          groups.map((g, i) => (
            <Section key={g.kind} first={i === 0} title={`${GROUPS[g.kind]} · ${g.count}`}>
              {g.count > g.rows.length && (
                <p className="muted qb-search__cut">
                  The first {g.rows.length} of {g.count}, best matches first.
                </p>
              )}
              <ResultRows rows={g.rows} q={q} linkAs={Link} onOpen={(r, from) => peek.open(r, from)} />
            </Section>
          ))
        )}
      </>
    );
  }

  return (
    <Doc className="qb qb-search" label={long ? SEARCH : undefined} title={long ? `Results for “${q}”` : SEARCH}>
      {/* D16's switch, the GM's alone, and only where there is a search for it
          to change. */}
      {gm && long && refused !== campaignId && (
        <div className="qb-search__deep">
          <TranscriptSwitch
            value={wantsDeep}
            onChange={(on) => navigate(searchPagePath(campaignId, q, { kinds, transcripts: on }), { replace: true })}
          />
        </div>
      )}
      {body}
      {peek.dialog}
    </Doc>
  );
}
