/**
 * The two lookup drawers (IS-171, IS-172, API-008): Rules & bestiary, and the
 * Wiki. Each is a search, and Insert puts what was found into the sheet's own
 * section — a record under Rules & bestiary, an article under Wiki (P10).
 *
 * The rules are the campaign's packs, as Find reads them (`search-all`,
 * `kinds=rule`), grouped as the drawing groups them: Bestiary for creatures,
 * Rules for everything else. Asking the rules a question (IS-189) is still
 * speculative, so this is search only. **Rules & bestiary also browses**
 * (#1243, `DrawerBrowse.jsx`): a Search | Browse switch, the kinds, then a kind
 * as a list; a row there previews and inserts exactly as a search result does. There is no "Convert stat blocks in
 * bulk" link (P9): conversion is lane 11's, between sheets.
 *
 * **A result can be read before it is inserted** (#1020, IS-472). Its title is
 * a button, and choosing it draws the entry in the drawer, in the results'
 * place — Table mode's own preview (`table/Preview.jsx`'s `Peek`: the page as
 * the GM reads it, a creature as its block, a rule as its text), which is how
 * Find does it. Insert is there too, and "Back to results" or Escape puts the
 * list back with focus on the result it came from. The search box stays, and
 * typing in it is another way back. The results are drawn in the order the
 * server sent them, which is the best name match first.
 */

import { useEffect, useRef, useState } from "react";
import { Busy, Button, Chip } from "../../../ui/index.js";
import { searchCampaign } from "../../../api/search.js";
import { kindWord, plainSummary } from "../../wiki/rulesBrowse.jsx";
import { Peek } from "../../table/Preview.jsx";
import { Done } from "./ResultActions.jsx";
import { keepWords, usePrepTools } from "./PrepTools.jsx";
import { DrawerBrowse } from "./DrawerBrowse.jsx";

const DEBOUNCE = 250;

/** `line` is "kind · excerpt": the record's (or the entry's) kind is first. */
const kindOf = (line) => (line || "").split(" · ")[0];
const restOf = (line) => (line || "").split(" · ").slice(1).join(" · ");
const capital = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

function useSearch(campaignId, kind, q) {
  const [answer, setAnswer] = useState({ key: null, items: [], failed: false });
  const query = q.trim();
  const key = query.length >= 2 ? `${kind}|${query}` : null;
  useEffect(() => {
    if (!key) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      searchCampaign(campaignId, query, { kinds: [kind], signal: ctrl.signal })
        .then((d) => setAnswer({ key, items: Array.isArray(d?.items) ? d.items : [], failed: false }))
        .catch((e) => {
          if (e?.name !== "AbortError") setAnswer({ key, items: [], failed: true });
        });
    }, DEBOUNCE);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [campaignId, kind, query, key]);
  const answered = key != null && answer.key === key;
  return { asking: Boolean(key), answered, items: answered ? answer.items : [], failed: answered && answer.failed };
}

/** Insert (or Keep, on Planning), and what became of it: on a row and in the preview. */
function Keep({ item, state, words, onKeep }) {
  if (state === "done") return <Done>{words.done}</Done>;
  return (
    <Button size="sm" busy={state === "busy"} aria-label={`${words.short} ${item.title}`} onClick={onKeep}>
      {state === "failed" ? "Try again" : words.short}
    </Button>
  );
}

function Hit({ item, state, words, onKeep, onPeek, meta: metaText, line }) {
  const meta = metaText ?? [capital(kindOf(item.line)), item.gm ? "GMs only" : null].filter(Boolean).join(" · ");
  const rest = line ?? restOf(item.line);
  return (
    <li className="lk">
      <div>
        {/* The title is the way to read it first. Its name says so, and
            carries the title it shows (WCAG 2.5.3). */}
        <button
          type="button"
          className="linkish lk__title"
          data-hit={item.id}
          aria-label={`Preview ${item.title}`}
          onClick={onPeek}
        >
          {item.title}
        </button>
        <div className="lk__meta">{meta}</div>
        {rest && <div className="lk__line">{rest}</div>}
      </div>
      <Keep item={item} state={state} words={words} onKeep={onKeep} />
    </li>
  );
}

function Lookup({ kind, label, placeholder, groupsOf, bodyOf, browsable = false }) {
  const ctx = usePrepTools();
  const { campaignId, insert } = ctx;
  const words = keepWords(ctx);
  const [q, setQ] = useState("");
  // The result being read, and what became of each Insert: kept here rather
  // than on the row, so the preview and the row say the same thing.
  const [peek, setPeek] = useState(null);
  const [kept, setKept] = useState({});
  // Search or Browse (rules only). Browse is mounted on first use and then
  // kept, so going back to Search and again to Browse finds the same place.
  const [mode, setMode] = useState("search");
  const [browsed, setBrowsed] = useState(false);
  const browsing = browsable && mode === "browse";
  const root = useRef(null);
  const backTo = useRef(null);
  const found = useSearch(campaignId, kind, q);
  const groups = groupsOf(found.items);

  const keep = async (item) => {
    setKept((k) => ({ ...k, [item.id]: "busy" }));
    try {
      await insert(bodyOf(item));
      setKept((k) => ({ ...k, [item.id]: "done" }));
    } catch {
      setKept((k) => ({ ...k, [item.id]: "failed" }));
    }
  };

  const back = () => {
    backTo.current = peek?.id ?? null;
    setPeek(null);
  };
  // Back from a preview, focus returns to the result it was opened from; if
  // that result has gone, to the search box.
  useEffect(() => {
    if (peek || backTo.current == null) return;
    const id = backTo.current;
    backTo.current = null;
    const hits = Array.from(root.current?.querySelectorAll("[data-hit]") ?? []);
    (hits.find((el) => el.dataset.hit === String(id)) ?? root.current?.querySelector("input"))?.focus();
  }, [peek]);

  return (
    <div className="lookup" ref={root}>
      {browsable && (
        <div className="row-wrap drw__tabs" role="group" aria-label="Rules">
          {["search", "browse"].map((m) => (
            <Button
              key={m}
              size="sm"
              aria-pressed={mode === m}
              onClick={() => {
                if (m === mode) return;
                setMode(m);
                setPeek(null);
                if (m === "browse") setBrowsed(true);
              }}
            >
              {m === "search" ? "Search" : "Browse"}
            </Button>
          ))}
        </div>
      )}
      <div hidden={browsing}>
        <input
          className="field"
          type="search"
          aria-label={label}
          placeholder={placeholder}
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setPeek(null);
          }}
        />
      </div>
      {browsable && browsed && (
        <div hidden={!browsing || Boolean(peek)}>
          <DrawerBrowse
            campaignId={campaignId}
            renderRow={(r) => (
              <Hit
                key={r.id}
                item={{ id: r.id, title: r.name, gm: r.visibility === "gm" }}
                meta={[kindWord(r), r.visibility === "gm" ? "GMs only" : null].filter(Boolean).join(" · ")}
                line={plainSummary(r.summary)}
                state={kept[r.id]}
                words={words}
                onKeep={() => keep({ id: r.id, title: r.name, gm: r.visibility === "gm" })}
                onPeek={() => setPeek({ id: r.id, title: r.name, gm: r.visibility === "gm" })}
              />
            )}
          />
        </div>
      )}
      {peek ? (
        <Peek
          target={{ kind, id: peek.id }}
          campaignId={campaignId}
          unchanged={ctx.sessionId ? "Nothing in the sheet changed." : "Nothing was kept."}
          close={
            <Button size="sm" variant="ghost" onClick={back}>
              Back to results
            </Button>
          }
          onKeyDown={(e) => {
            if (e.key !== "Escape") return;
            // Escape is the way back to the list. In the phone's Tools sheet
            // it would otherwise close the whole sheet under the preview.
            e.preventDefault();
            e.stopPropagation();
            back();
          }}
        >
          {() => (
            <div className="drawer__acts">
              <Keep item={peek} state={kept[peek.id]} words={words} onKeep={() => keep(peek)} />
              {peek.gm && (
                <Chip kind="gm" icon="gm-only">
                  GMs only
                </Chip>
              )}
            </div>
          )}
        </Peek>
      ) : browsing ? null : (
        <>
          {found.asking && !found.answered && <Busy>Searching…</Busy>}
          {found.failed && (
            <p className="tfield__err" role="alert">
              The search did not answer. Try again.
            </p>
          )}
          {found.answered && !found.failed && found.items.length === 0 && (
            <p className="muted" role="status">
              Nothing matches “{q.trim()}”.
            </p>
          )}
          {groups.map((g) => (
            <div key={g.label} className="lookup__group">
              {g.label && <span className="label">{g.label}</span>}
              <ul className="drawer__rows">
                {g.items.map((item) => (
                  <Hit
                    key={item.id}
                    item={item}
                    state={kept[item.id]}
                    words={words}
                    onKeep={() => keep(item)}
                    onPeek={() => setPeek(item)}
                  />
                ))}
              </ul>
            </div>
          ))}
        </>
      )}
    </div>
  );
}

export function RulesDrawer() {
  return (
    <Lookup
      kind="rule"
      label="Search rules and bestiary"
      placeholder="poison, concealed, adder…"
      groupsOf={(items) => {
        // The group of the best match is first (#1020): a rule called what
        // was typed is not put under a creature that only mentions it.
        const groups = [];
        for (const item of items) {
          const name = /creature/i.test(kindOf(item.line)) ? "Bestiary" : "Rules";
          const group = groups.find((g) => g.label === name);
          if (group) group.items.push(item);
          else groups.push({ label: name, items: [item] });
        }
        return groups;
      }}
      bodyOf={(item) => ({ kind: "rule", reference_entry_id: item.id })}
      browsable
    />
  );
}

export function WikiDrawer() {
  return (
    <Lookup
      kind="wiki"
      label="Search the wiki"
      placeholder="A place, a person, a thing…"
      groupsOf={(items) => (items.length ? [{ label: null, items }] : [])}
      bodyOf={(item) => ({ kind: "lore", lore_entry_id: item.id })}
    />
  );
}
