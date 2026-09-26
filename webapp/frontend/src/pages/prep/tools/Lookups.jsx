/**
 * The two lookup drawers (IS-171, IS-172, API-008): Rules & bestiary, and the
 * Wiki. Each is a search, and Insert puts what was found into the sheet's own
 * section — a record under Rules & bestiary, an article under Wiki (P10).
 *
 * The rules are the campaign's packs, as Find reads them (`search-all`,
 * `kinds=rule`), grouped as the drawing groups them: Bestiary for creatures,
 * Rules for everything else. Asking the rules a question (IS-189) is still
 * speculative, so this is search only. There is no "Convert stat blocks in
 * bulk" link (P9): conversion is lane 11's, between sheets.
 */

import { useEffect, useState } from "react";
import { Busy, Button } from "../../../ui/index.js";
import { searchCampaign } from "../../../api/search.js";
import { Done } from "./ResultActions.jsx";
import { keepWords, usePrepTools } from "./PrepTools.jsx";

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

function Hit({ item, body }) {
  const ctx = usePrepTools();
  const { insert } = ctx;
  const words = keepWords(ctx);
  const [state, setState] = useState("idle");
  const go = async () => {
    setState("busy");
    try {
      await insert(body);
      setState("done");
    } catch {
      setState("failed");
    }
  };
  const meta = [capital(kindOf(item.line)), item.gm ? "GM only" : null].filter(Boolean).join(" · ");
  return (
    <li className="lk">
      <div>
        <div className="lk__title">{item.title}</div>
        <div className="lk__meta">{meta}</div>
        {restOf(item.line) && <div className="lk__line">{restOf(item.line)}</div>}
      </div>
      {state === "done" ? (
        <Done>{words.done}</Done>
      ) : (
        <Button size="sm" busy={state === "busy"} aria-label={`${words.short} ${item.title}`} onClick={go}>
          {state === "failed" ? "Try again" : words.short}
        </Button>
      )}
    </li>
  );
}

function Lookup({ kind, label, placeholder, groupsOf, bodyOf }) {
  const { campaignId } = usePrepTools();
  const [q, setQ] = useState("");
  const found = useSearch(campaignId, kind, q);
  const groups = groupsOf(found.items);
  return (
    <div className="lookup">
      <input
        className="field"
        type="search"
        aria-label={label}
        placeholder={placeholder}
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {found.asking && !found.answered && <Busy>Searching…</Busy>}
      {found.failed && (
        <p className="tfield__err" role="alert">
          The search did not answer. Try again in a moment.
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
              <Hit key={item.id} item={item} body={bodyOf(item)} />
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

export function RulesDrawer() {
  return (
    <Lookup
      kind="rule"
      label="Search rules and bestiary"
      placeholder="poison, concealed, adder…"
      groupsOf={(items) =>
        [
          { label: "Bestiary", items: items.filter((i) => /creature/i.test(kindOf(i.line))) },
          { label: "Rules", items: items.filter((i) => !/creature/i.test(kindOf(i.line))) },
        ].filter((g) => g.items.length)
      }
      bodyOf={(item) => ({ kind: "rule", reference_entry_id: item.id })}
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
