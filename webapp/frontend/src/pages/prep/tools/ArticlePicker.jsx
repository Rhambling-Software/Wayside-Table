/**
 * Picking an article from inside a tool (PR-138): search, results grouped by
 * kind, and what was chosen as chips that come off again.
 *
 * The drawing's three states: "Results, by kind", "Searching…", and "No article
 * matches. The Wiki drawer can start one." A tool that takes one article
 * (Read-aloud's subject, the NPC Voice cues are for) replaces its choice; a
 * tool that takes several (grounding) adds to them.
 *
 * A result is one button, its title: pressing the name chooses it. It was a
 * title with a "Choose" link beside it, and on the map's marker form, outside
 * the prep sheet whose styles laid the two out, they ran together as
 * "AramoreChoose". Its styles are its own now, so it looks the same anywhere.
 */

import { useEffect, useId, useState } from "react";
import { Icon, InlineError } from "../../../ui/index.js";
import { fetchLoreEntries } from "../../../api/campaigns.js";
import { ENTRY_TYPE_PLURAL_LABELS } from "../../../entryTypes.js";
import "./ArticlePicker.css";

const DEBOUNCE = 250;

const groupOf = (t) => ENTRY_TYPE_PLURAL_LABELS[t] || "Other";

export function ArticlePicker({ campaignId, label, value, onChange, multiple = false, entryType = null }) {
  const [q, setQ] = useState("");
  const [answer, setAnswer] = useState({ key: null, items: [] });
  const [tries, setTries] = useState(0);
  const id = useId();
  const chosen = multiple ? (value ?? []) : value ? [value] : [];
  const query = q.trim();
  const key = query.length >= 2 ? `${entryType ?? ""}|${query}` : null;

  useEffect(() => {
    if (!key) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      fetchLoreEntries(campaignId, { search: query, entryType }, { signal: ctrl.signal, cache: false })
        .then((rows) => setAnswer({ key, items: Array.isArray(rows) ? rows.slice(0, 12) : [] }))
        .catch((e) => {
          if (e?.name !== "AbortError") setAnswer({ key, items: [], failed: true });
        });
    }, DEBOUNCE);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [campaignId, key, query, entryType, tries]);

  const answered = key != null && answer.key === key;
  const results = answered ? answer.items.filter((r) => !chosen.some((c) => c.id === r.id)) : [];
  const groups = [];
  for (const r of results) {
    const g = groupOf(r.entry_type);
    const at = groups.find((x) => x.label === g);
    if (at) at.items.push(r);
    else groups.push({ label: g, items: [r] });
  }

  const pick = (entry) => {
    const slim = { id: entry.id, title: entry.title, entry_type: entry.entry_type };
    onChange(multiple ? [...chosen, slim] : slim);
    setQ("");
  };
  const drop = (entry) => onChange(multiple ? chosen.filter((c) => c.id !== entry.id) : null);

  return (
    <div className="pick">
      <label className="drawer__sub drawer__lab pick__lab" htmlFor={id}>
        {label}
      </label>
      {chosen.length > 0 && (
        <span className="row-wrap pick__chosen">
          {chosen.map((c) => (
            <span key={c.id} className="chip">
              <Icon name="wiki" /> {c.title}
              <button type="button" className="pick__x" aria-label={`Take off ${c.title}`} onClick={() => drop(c)}>
                ×
              </button>
            </span>
          ))}
        </span>
      )}
      {(multiple || chosen.length === 0) && (
        <input
          id={id}
          className="field"
          type="search"
          value={q}
          placeholder="Search the wiki"
          autoComplete="off"
          onChange={(e) => setQ(e.target.value)}
        />
      )}
      {key && !answered && (
        <p className="busy pick__state" role="status">
          <span className="spin" aria-hidden="true" />
          <span>Searching…</span>
        </p>
      )}
      {answered && answer.failed && (
        <InlineError
          onRetry={() => {
            setAnswer({ key: null, items: [] });
            setTries((n) => n + 1);
          }}
        >
          The search didn’t answer.
        </InlineError>
      )}
      {answered && !answer.failed && results.length === 0 && (
        <p className="muted pick__state" role="status">
          No article matches. The Wiki drawer can start one.
        </p>
      )}
      {groups.map((g) => (
        <div key={g.label} className="pick__group">
          <span className="label">{g.label}</span>
          <ul className="pick__rows">
            {g.items.map((r) => (
              <li key={r.id}>
                <button type="button" className="pick__opt" onClick={() => pick(r)} aria-label={`Choose ${r.title}`}>
                  {r.title}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
